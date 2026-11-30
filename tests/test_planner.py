import unittest

from video_free_generator.planner import make_plan


class BriefTests(unittest.TestCase):
    def test_explicit_fox_shot_and_exact_closing(self):
        film = make_plan('A 9-second video: red fox; end with «Stay curious.»')
        first, end = film['scenes']
        self.assertEqual((first['query'], first['lang']), ('red fox', 'en'))
        self.assertEqual((end['kind'], end['query'], end['narration']), ('endcard', '', 'Stay curious.'))
        self.assertAlmostEqual(first['duration'] + end['duration'], 9)

    def test_spoken_directions_removed_but_subject_and_visuals_survive(self):
        rows = make_plan('Haz un anuncio de 28 segundos para una agencia de aduanas. '
                         'Enseña un camión cargando doce palés y un ferry saliendo del puerto. '
                         'Que se vea una declaración actualizándose. Sin planos repetidos. '
                         'Termina con «Reserva tu demo» con música animada.')['scenes']
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]['title'], 'Una agencia de aduanas')
        self.assertIn('truck', rows[0]['query'])
        self.assertIn('pallets', rows[0]['query'])
        self.assertIn('ferry', rows[1]['query'])
        self.assertIn('declaration', rows[2]['query'])
        self.assertEqual(rows[-1]['narration'], 'Reserva tu demo')
        speech = ' '.join(s['narration'].lower() for s in rows)
        for direction in ('enseña', 'que se vea', 'música', 'repetidos', 'termina con'):
            self.assertNotIn(direction, speech)

    def test_general_subject_outside_the_three_story_seeds(self):
        rows = make_plan('Haz un anuncio sobre inspecciones de ascensores')['scenes']
        self.assertEqual(len(rows), 3)
        self.assertEqual(len({s['query'] for s in rows}), 3)
        self.assertTrue(all('elevators' in s['query'] and s['lang']=='es' for s in rows))
        generic = make_plan('Create a short film about handmade ceramic mugs')['scenes']
        self.assertEqual(len(generic),3)
        self.assertTrue(all('ceramic' in s['query'] and s['lang']=='en' for s in generic))

    def test_requested_english_uses_a_bilingual_seed(self):
        rows = make_plan('Crea un spot en inglés sobre camiones. Termina con «Book a demo.»')['scenes']
        self.assertTrue(all(s['lang']=='en' for s in rows))
        self.assertIn('loading bay', rows[0]['narration'])
        self.assertEqual(rows[-1]['narration'], 'Book a demo.')

    def test_cross_language_free_text_needs_translation_or_supplied_script(self):
        prompt = ('Haz un spot de 28 segundos en inglés para una herramienta que automatiza aduanas. '
                  'Enseña un camión cargando doce palés y un ferry saliendo del puerto. '
                  'Que se vea una declaración actualizándose. Termina con «Book a demo at example.com».')
        with self.assertRaisesRegex(ValueError, r'--ollama-model.*final language'):
            make_plan(prompt)
        rows = make_plan('Crea un spot en inglés: un camión cargando, un ferry en el puerto. '
                         'Narración: «The freight is ready. Track each shipment.» '
                         'Cierra con «Book a demo at example.com.»')['scenes']
        self.assertEqual([s['narration'] for s in rows],
                         ['The freight is ready.', 'Track each shipment.', 'Book a demo at example.com.'])
        self.assertTrue(all(s['lang']=='en' for s in rows))
        self.assertIn('truck', rows[0]['query'])
        self.assertIn('ferry', rows[1]['query'])

    def test_incomplete_caption_to_shot_mapping_is_explicit(self):
        with self.assertRaisesRegex(ValueError, 'one spoken sentence per shot'):
            make_plan('Crea un vídeo: un camión, un barco, un tren. '
                      'Narración: «El camión sale. El tren llega.»')


if __name__ == '__main__':
    unittest.main()
