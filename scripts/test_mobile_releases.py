"""Offline regression checks for the real Home dashboard release selector."""
import ast
import unittest
from pathlib import Path

SERVER=Path(__file__).resolve().parents[1]/'deploy/dashboard/server.py'
def selector():
    tree=ast.parse(SERVER.read_text())
    names={'MOBILE_API','MOBILE_REPO'}
    nodes=[n for n in tree.body if isinstance(n,ast.Import) and any(x.name=='re' for x in n.names)
           or isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in names for t in n.targets)
           or isinstance(n,ast.FunctionDef) and n.name=='select_mobile_release']
    scope={}
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(SERVER),'exec'),scope)
    return scope['select_mobile_release']

def release(number,attempt=1):
    tag=f'home-mobile-{number}-{attempt}'
    def asset(name):
        return dict(name=name,size=1000,state='uploaded',browser_download_url=f'https://github.com/b3njaram/jobbi-music/releases/download/{tag}/{name}')
    return dict(tag_name=tag,draft=False,prerelease=True,assets=[
        asset('Jobbi-Home-Music-Android-2.0.2-PREVIEW.apk'),
        asset('Jobbi-Home-Music-iOS-1.2.1-UNSIGNED.ipa'),asset('SHA256SUMS.txt')])

class MobileTests(unittest.TestCase):
    def test_newest_complete_preview(self):
        incomplete=release(13);incomplete['assets'].pop()
        result=selector()([release(9),release(12,1),incomplete,release(12,2)])
        self.assertEqual(result['tag'],'home-mobile-12-2')
        self.assertEqual(result['android']['version'],'2.0.2')
        self.assertEqual(result['ios']['version'],'1.2.1')
    def test_home_release_4_1(self):
        current=release(4,1)
        for asset in current['assets']:
            old=asset['name']
            asset['name']=old.replace('2.0.2','2.1.0').replace('1.2.1','1.3.1')
            asset['browser_download_url']=asset['browser_download_url'].replace(old,asset['name'])
        result=selector()([current])
        self.assertEqual(result['tag'],'home-mobile-4-1')
        self.assertEqual(result['android']['version'],'2.1.0')
        self.assertEqual(result['ios']['version'],'1.3.1')
        install=ast.parse((SERVER.parents[2]/'scripts/install.py').read_text())
        pins=next(ast.literal_eval(n.value) for n in install.body if isinstance(n,ast.Assign) and any(isinstance(k,ast.Name) and k.id=='PINS' for k in n.targets))
        self.assertEqual(pins['navidrome'],'c97ca621823419f58d0f20e772dde5de5080c8c0')
    def test_permanent_removal_mobile_release(self):
        current=release(5,1)
        for asset in current['assets']:
            old=asset['name']
            asset['name']=old.replace('2.0.2','2.1.1').replace('1.2.1','1.3.2')
            asset['browser_download_url']=asset['browser_download_url'].replace(old,asset['name'])
        result=selector()([release(4,1),current])
        self.assertEqual(result['tag'],'home-mobile-5-1')
        self.assertEqual(result['android']['version'],'2.1.1')
        self.assertEqual(result['ios']['version'],'1.3.2')
    def test_current_import_and_session_mobile_release(self):
        current=release(8,1)
        for asset in current['assets']:
            old=asset['name']
            asset['name']=old.replace('2.0.2','2.1.2').replace('1.2.1','1.3.3')
            asset['browser_download_url']=asset['browser_download_url'].replace(old,asset['name'])
        result=selector()([release(5,1),current])
        self.assertEqual(result['tag'],'home-mobile-8-1')
        self.assertEqual(result['android']['version'],'2.1.2')
        self.assertEqual(result['ios']['version'],'1.3.3')
        install=ast.parse((SERVER.parents[2]/'scripts/install.py').read_text())
        pins=next(ast.literal_eval(n.value) for n in install.body if isinstance(n,ast.Assign) and any(isinstance(k,ast.Name) and k.id=='PINS' for k in n.targets))
        self.assertEqual(pins['movies'],'c69bc563008629c8858392d2ac518a7f2dca8f1a')
    def test_untrusted_or_unpublished_assets_excluded(self):
        bad=release(14);bad['assets'][0]['browser_download_url']='https://evil.example/app.apk'
        draft=release(20);draft['draft']=True
        unrelated=release(30);unrelated['tag_name']='android-v2.0.2'
        self.assertEqual(selector()([bad,draft,unrelated]),{'state':'not_published'})
        self.assertEqual(selector()({}),{'state':'unavailable'})
    def test_missing_assets_or_bad_sizes_are_not_current(self):
        bad=release(10);bad['assets'][1]['size']=0
        self.assertEqual(selector()([bad]),{'state':'not_published'})

if __name__=='__main__':unittest.main()


