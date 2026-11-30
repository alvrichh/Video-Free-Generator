# Free stock footage

The default provider searches Wikimedia Commons with the public MediaWiki API. It reads machine-readable licensing and attribution, ranks matches by the search words in the title and downloads one film clip per selected scene. Search in concrete visual terms such as `red fox`, `forklift` or `ferry terminal`. Video, language and licence metadata come from the file record. Keep the attribution, original work URL, licence and description of edits with the published film. A frame-by-frame preview helps catch adjacent subjects the search engine also returns. [MediaWiki file metadata](https://www.mediawiki.org/wiki/API:Imageinfo) · [Reusing Commons content](https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia)

The default `auto` mode asks Pexels first when `PEXELS_API_KEY` is set, then Commons, and draws motion graphics for any scene neither covers. A Pexels error never stops the film: the scene moves on to Commons.

| Provider | Setup | What is recorded |
| --- | --- | --- |
| `commons` | Internet connection, no account or API key. | Commons file page, licence name and licence URL. The creator credit uses the plain text of the file's explicit attribution instructions when supplied, otherwise the artist field. The selector accepts identified CC BY and CC0 terms and explicit public-domain records. It skips records with declared restrictions and share-alike or ambiguous terms. Rights can depend on the jurisdiction of publication. |
| `pexels` | Set the environment variable `PEXELS_API_KEY` to your own free key. The key is sent only to the official API. | Pexels video URL, creator and Pexels License. Use the finished film in your project and credit the creator and Pexels. Review identifiable people and brands in promotional uses. [Free API and guidelines](https://www.pexels.com/api/documentation/) · [Pexels License](https://www.pexels.com/license/) |
| `local` | Supply a directory of videos you can publish. The filename or sidecar title must contain at least one of the scene's search words. Clips matching more distinct words rank first. When every match has been used, the provider returns no clip. MP4, M4V, MOV, WebM, OGV and MKV are recognised. | Supply optional licence metadata in a sibling file. Without it, credits say “User supplied”. Local files are identified by their content, so renamed copies only count once in a film. |

For a local clip called `forklift.mp4`, place `forklift.mp4.json` next to it:

```json
{
  "title": "Warehouse loading bay",
  "creator": "Your production team",
  "source_url": "",
  "license": "Owned footage",
  "license_url": ""
}
```

The cache holds search metadata and the successfully downloaded videos. A repeated query can reuse downloaded clips offline. The provider favours a 720p source and limits downloads to 96 MiB per clip. Keep the cache out of version control. Removing it refreshes stock selections.

## What goes into a film credit

Include the title, creator, source URL, licence name and URL, plus a short description of the actual changes (for example trimming, cropping, removing the original sound or adding captions). When posting a film on a service that strips MP4 metadata, put its credits in the accompanying description or link the viewer to them. Follow any special attribution given on the source page. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
