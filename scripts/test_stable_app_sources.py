import unittest
from stable_app_sources import stable
class Sources(unittest.TestCase):
    def test_only_stable_semantic_versions(self):
        def row(tag,**kw):return {'tag_name':tag,'draft':False,'prerelease':False,**kw}
        self.assertEqual(stable([[row('v1.2.0'),row('home-mobile-42-1'),row('v3.0.0',prerelease=True),row('v5.0.0',draft=True),row('v1.10.0')]])['tag_name'],'v1.10.0')
        self.assertIsNone(stable([[row('home-mobile-42-1',prerelease=True)]]))
