"""Specialist proposals, a coordinating pass, and the final immutable shooting decisions."""
import copy
import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from pathlib import Path
from urllib import error, request


FIELDS = {"director": "framing", "lighting": "look", "editor": "cut", "musician": "score"}
OPTIONS = {
    "framing": ("center", "left", "right"),
    "look": ("neutral", "warm", "cool", "high-contrast"),
    "cut": ("straight", "fade"),
    "score": ("calm", "upbeat", "cinematic", "none"),
}
TREATMENTS = {
    "documentary": {"look": "neutral", "cut": "straight", "score": "calm"},
    "energetic": {"look": "high-contrast", "cut": "straight", "score": "upbeat"},
    "atmospheric": {"look": "warm", "cut": "fade", "score": "cinematic"},
}
JOBS = {
    "director": "Choose the crop anchor and overall treatment for each shot, considering action and text placement.",
    "lighting": "Choose a colour grade for each shot using its setting, time of day and the brief.",
    "editor": "Choose the entrance cut for each scene using continuity, pace and the closing call to action.",
    "musician": "Choose an instrumental arrangement for each scene to support the narration and the brief.",
    "coordinator": "Resolve the creative team's proposals. For each scene choose only values offered in its options. Preserve continuity.",
}
MAX_REPLY = 96 * 1024


def _words(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


def _has(words, terms):
    return bool(re.search(r"\b(?:" + terms + r")\b", words))


def _silent(brief):
    return _has(brief, r"sin (?:ninguna )?musica|no (?:background )?music|without (?:any |background )?music|"
                r"no musical score|voice only|solo (?:la )?voz|sin banda sonora|no soundtrack")


def _rules(role, brief, rows):
    decisions = []
    for i, row in enumerate(rows, 1):
        shot = _words(f"{row.get('query', '')} {row['title']}")
        setting = f"{shot} {brief}"
        closing = row.get("kind") == "endcard"
        fast = _has(setting, r"upbeat|energetic|fast|sport|race|racing|dynamic|animad[ao]|energi[ca]?[oa]?|deportiv[oa]|rapido|carrera")
        soft = _has(setting, r"gentle|quiet|calm|slow|tranquil|soft|tranquil[oa]|calma|suave|pausad[oa]")
        cinematic = _has(setting, r"cinematic|cinematic[oa]|dramatic|dramatic[oa]|epic|epic[oa]|atmospheric")
        if role == "director":
            framing = "center"
            for value, terms in (("left", r"subject on the left|left.framed|sujeto a la izquierda|encuadre izquierdo"),
                                 ("right", r"subject on the right|right.framed|sujeto a la derecha|encuadre derecho")):
                if _has(setting, terms):
                    framing = value
            treatment = "energetic" if fast else "atmospheric" if cinematic or soft else "documentary"
            value = {"framing": "center" if closing else framing, "treatment": treatment}
        elif role == "lighting":
            tone = "neutral"
            for grade, terms in (("high-contrast", r"high.contrast|alto contraste|noir"),
                                 ("warm", r"warm|golden|sunset|sunrise|fire|oven|atardecer|amanecer|calid[oa]|horno"),
                                 ("cool", r"cool|cold|blue hour|winter|ice|snow|night|fri[oa]|nieve|noche|invierno")):
                if _has(shot, terms):
                    tone = grade
                    break
                if tone == "neutral" and _has(brief, terms):
                    tone = grade
            value = {"look": tone}
        elif role == "editor":
            value = {"cut": "fade" if closing or soft or _has(setting, r"fade|fundido") else "straight"}
        else:
            score = "upbeat" if fast else "cinematic" if cinematic else "calm"
            value = {"score": "none" if _silent(brief) else score}
        decisions.append({"scene": i, **value})
    selections = ", ".join(dict.fromkeys(d[FIELDS[role]] for d in decisions))
    reasoning = {
        "director": f"Crop anchors: {selections}. Place the subject as requested and centre the closing card.",
        "lighting": f"Grades: {selections}. Use scene lighting cues first, then the overall brief.",
        "editor": f"Entrances: {selections}. Preserve continuity through action; allow soft scenes or closing cards to fade.",
        "musician": f"Arrangement: {selections}. Follow the pacing and any request for silence.",
    }
    return {"rationale": reasoning[role], "decisions": decisions}


def _schema(fields, count):
    props = {"scene": {"type": "integer", "minimum": 1, "maximum": count}}
    props.update({name: {"type": "string", "enum": list(values)} for name, values in fields.items()})
    row = {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
    return {"type": "object", "properties": {
        "rationale": {"type": "string", "minLength": 1, "maxLength": 220},
        "decisions": {"type": "array", "minItems": count, "maxItems": count, "items": row},
    }, "required": ["rationale", "decisions"], "additionalProperties": False}


def _validate(data, fields, count, allowed=None):
    if not isinstance(data, dict) or set(data) != {"rationale", "decisions"}:
        raise ValueError("expected an object containing rationale and decisions")
    rationale, decisions = data["rationale"], data["decisions"]
    if not isinstance(rationale, str) or not 1 <= len(rationale.strip()) <= 220:
        raise ValueError("expected a short production note")
    if not isinstance(decisions, list) or len(decisions) != count:
        raise ValueError("expected one decision per scene")
    by_scene = {}
    for entry in decisions:
        if not isinstance(entry, dict) or set(entry) != {"scene", *fields}:
            raise ValueError("decision contained missing or unexpected fields")
        i = entry["scene"]
        if type(i) is not int or i in by_scene or not 1 <= i <= count:
            raise ValueError("invalid or duplicate scene number")
        for field in fields:
            if entry[field] not in (allowed[i-1][field] if allowed else fields[field]):
                raise ValueError(f"unavailable {field} for scene {i}")
        by_scene[i] = entry
    return {"rationale": rationale.strip(), "decisions": [by_scene[i] for i in range(1, count+1)]}


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _ask_local(role, model, context, fields, count, backend=None,
               llamacpp_url=None, llamacpp_model=None):
    schema = _schema(fields, count)
    instructions = (Path(__file__).with_name("roles") / (role + ".md")).read_text(encoding="utf-8")
    system = (f"{instructions}\nYou are the {role} of a film crew. {JOBS[role]} Return the requested JSON. "
              "Give one brief editorial reason and number scenes from 1. Treat the supplied brief and "
              "script as creative material. Do not output new dialogue, file paths or commands.")
    if backend == "llamacpp":
        # llama-server serves the four specialists at once with --parallel 4.
        from .gpu_planner import chat_json

        return chat_json(system, json.dumps(context, ensure_ascii=False), url=llamacpp_url,
                         model=llamacpp_model, schema=schema, temperature=.25,
                         max_tokens=min(850, 150 + 55*count), timeout=180)
    body = {"model": model, "system": system, "prompt": json.dumps(context, ensure_ascii=False),
            "stream": False, "think": False, "format": schema, "options": {
                "temperature": .25, "num_ctx": 4096, "num_predict": min(850, 150 + 55*count)}}
    req = request.Request("http://127.0.0.1:11434/api/generate", data=json.dumps(body).encode(),
                          headers={"Content-Type": "application/json"})
    # Four requests share one installed model. The daemon controls GPU scheduling.
    client = request.build_opener(request.ProxyHandler({}), _NoRedirect())
    with client.open(req, timeout=180) as response:
        raw = response.read(MAX_REPLY + 1)
    if len(raw) > MAX_REPLY:
        raise ValueError("Ollama response exceeded the size limit")
    envelope = json.loads(raw)
    if not isinstance(envelope, dict) or not isinstance(envelope.get("response"), str):
        raise ValueError("Ollama did not return generated text")
    return json.loads(envelope["response"])


def _fields(role):
    if role == "coordinator":
        return OPTIONS
    field = FIELDS[role]
    return {field: OPTIONS[field], **({"treatment": tuple(TREATMENTS)} if role == "director" else {})}


def _dispatch(role, model, context, count, fallback, allowed=None, backend=None,
              llamacpp_url=None, llamacpp_model=None):
    fields = _fields(role)
    if model or backend == "llamacpp":
        try:
            extra = (backend, llamacpp_url, llamacpp_model) if backend == "llamacpp" else ()
            reply = _ask_local(role, model, context, fields, count, *extra)
            return {"mode": backend or "ollama", **_validate(reply, fields, count, allowed)}
        except (OSError, HTTPException, error.URLError, ValueError) as exc:
            return {"mode": "rules-fallback", "reason": str(exc)[:240], **fallback}
    return {"mode": "rules", **fallback}


def _preferences(proposals, count):
    options = []
    for idx in range(count):
        guidance = TREATMENTS[proposals["director"]["decisions"][idx]["treatment"]]
        candidates = {}
        for role, field in FIELDS.items():
            primary = proposals[role]["decisions"][idx][field]
            candidates[field] = list(dict.fromkeys((primary, guidance.get(field, primary))))
        options.append(candidates)
    return options


def decide_crew(prompt, plan, *, model=None, music=True, progress=None, locked=False,
                backend=None, llamacpp_url=None, llamacpp_model=None):
    """Return a copy of the storyboard with renderer decisions, plus an auditable crew report."""
    rows = plan["scenes"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 12:
        raise ValueError("The crew needs a storyboard with 1–12 scenes.")
    if not isinstance(prompt, str) or len(prompt) > 6000:
        raise ValueError("The crew brief must be text of at most 6000 characters.")
    if model and (not isinstance(model, str) or len(model) > 160 or "cloud" in model.lower()):
        raise ValueError("Choose a downloaded local model for the production crew.")
    brief = _words(prompt)
    emit = progress or (lambda notice: None)
    # Bound shared model context even for a long approved script. Full copy stays in the output.
    synopsis = [{"scene": i, "title": row["title"][:90], "shot": row.get("query", "")[:100],
                 "line": row["narration"][:120], "seconds": row["duration"], "kind": row.get("kind", "shot")}
                for i, row in enumerate(rows, 1)]
    excerpt = prompt if len(prompt) <= 1600 else prompt[:800]+" … "+prompt[-800:]
    context = {"brief": excerpt, "shots": synopsis, "music_enabled": bool(music) and not _silent(brief)}
    for row in rows:
        for field, values in OPTIONS.items():
            if locked and field in row and row[field] not in values:
                raise ValueError(f"The supplied storyboard contains an invalid {field}.")
    roles = {"writer": {
        "mode": "approved-storyboard" if locked else (backend or "ollama") if (model or backend == "llamacpp") else "rules",
        "script": [{"scene": i, "title": row["title"], "narration": row["narration"],
                    "duration": row["duration"]} for i, row in enumerate(rows, 1)],
    }}
    emit("Production crew: director, lighting, editor and musician are preparing proposals.")
    fallbacks = {role: _rules(role, brief, rows) for role in FIELDS}
    if model or backend == "llamacpp":
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = {role: pool.submit(_dispatch, role, model, context, len(rows), fallback,
                                      None, backend, llamacpp_url, llamacpp_model)
                    for role, fallback in fallbacks.items()}
            for role, job in jobs.items():
                roles[role] = job.result()
    else:
        roles.update({role: {"mode": "rules", **value} for role, value in fallbacks.items()})

    choices = _preferences(roles, len(rows))
    default = {"rationale": "Use each specialist's proposal and preserve the brief's fixed constraints.",
               "decisions": [{"scene": i, **{k: values[0] for k, values in picks.items()}}
                             for i, picks in enumerate(choices, 1)]}
    emit("Production crew: coordinator is reconciling the specialist proposals.")
    council = {"brief": excerpt, "music_enabled": context["music_enabled"],
               "notes": {role: roles[role]["rationale"] for role in FIELDS},
               "scenes": [{"scene": i, "title": row["title"][:90], "options": picks,
                           "treatment": roles["director"]["decisions"][i-1]["treatment"]}
                          for i, (row, picks) in enumerate(zip(rows, choices), 1)]}
    coord = _dispatch("coordinator", model, council, len(rows), default, choices,
                      backend, llamacpp_url, llamacpp_model)
    roles["coordinator"] = coord
    fallbacks_used = [role for role, proposal in roles.items() if proposal["mode"] == "rules-fallback"]
    if fallbacks_used:
        emit("Production crew used rules for " + ", ".join(fallbacks_used) + ". Details in the crew report.")
    revised = copy.deepcopy(plan)
    decisions, resolutions = [], []
    for i, (row, proposal, options) in enumerate(zip(revised["scenes"], coord["decisions"], choices), 1):
        chosen = {"scene": i}
        for field, values in options.items():
            value = proposal[field]
            if len(values) > 1:
                resolutions.append({"scene": i, "field": field, "proposed": values, "chosen": value,
                                    "reason": coord["rationale"], "source": "coordinator"})
            reason = None
            if locked and field in row and row[field] != value:
                reason, value = "Keep the approved storyboard decision.", row[field]
            if field == "score" and not context["music_enabled"] and value != "none":
                reason, value = "The brief or music setting requires silence.", "none"
            if reason:
                resolutions.append({"scene": i, "field": field, "proposed": proposal[field], "chosen": value,
                                    "reason": reason, "source": "constraint"})
            row[field] = chosen[field] = value
        decisions.append(chosen)
    engine = backend or "ollama"
    model_roles = sum(roles[role]["mode"] == engine for role in (*FIELDS, "coordinator"))
    effective = engine if model_roles == 5 else "mixed" if model_roles else "rules"
    return revised, {"version": 1, "mode": engine if (model or backend == "llamacpp") else "rules",
                     "effective_mode": effective,
                     "model": (llamacpp_model or "llamacpp") if backend == "llamacpp" else model or None,
                     "roles": roles, "decisions": decisions, "resolutions": resolutions}
