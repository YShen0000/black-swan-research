import unittest
from pathlib import Path

from . import roadmap


class RoadmapTest(unittest.TestCase):
    def test_roadmap_covers_registered_routes_and_experiments(self):
        root = Path(__file__).parent
        data = roadmap.load(root)
        self.assertEqual(len(data['route_nodes']), data['counts']['routes'])
        self.assertEqual(len(data['experiments']), data['counts']['experiments'])
        self.assertEqual(roadmap.validate(data), [])
        self.assertIn('factor', data['branch_status'])
        self.assertEqual(data['branch_status']['factor']['status'], 'blocked')

    def test_roadmap_keeps_search_boundaries_explicit(self):
        data = roadmap.load(Path(__file__).parent)
        rules = '\n'.join(data['search_boundaries'])
        self.assertIn('COVID', rules)
        self.assertIn('Route B Global Gate', rules)
        self.assertIn('国家队', rules)

