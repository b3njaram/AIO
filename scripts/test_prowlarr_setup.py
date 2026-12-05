import copy,json,unittest
from unittest.mock import Mock
import prowlarr_setup as m

class Tests(unittest.TestCase):
    def setUp(self):
        self.row={'name':'Fixture','implementation':'Cardigann','definitionName':'fixture','protocol':'torrent','fields':[{'name':'apiKey','label':'API key','type':'password','value':'do-not-return'},{'name':'mode','type':'select','selectOptions':[{'value':1,'name':'One'}]},{'name':'internal','type':'hidden','value':'hidden'}]}
        self.id=m.identity(self.row)
        self.installed=[]
        self.ops=[]
    def call(self,path,data=None):
        self.ops.append((path,copy.deepcopy(data)))
        if path.endswith('/schema'):return [copy.deepcopy(self.row)]
        if path=='/api/v1/appprofile':return [{'id':7,'name':'Standard'}]
        if path.endswith('/test'):return None
        if data is None:return self.installed
        self.installed.append({'id':2,'name':data['name'],'enable':True})
        return {'id':2}
    def test_privacy_classification(self):
        for supplied,expected in [('public','public'),('private','private'),('semiPrivate','semiprivate'),(None,'unknown')]:
            self.row['privacy']=supplied
            result=m.handle(self.call,{'action':'list'})
            self.assertEqual(result['templates'][0]['privacy'],expected)
    def test_catalog_and_fields_redacted(self):
        for action in ({'action':'list'},{'action':'fields','id':self.id}):
            result=m.handle(self.call,action)
            self.assertNotIn('do-not-return',json.dumps(result))
            self.assertNotIn('hidden',json.dumps(result))
    def test_test_before_create_and_duplicate_refused(self):
        data={'action':'add','id':self.id,'name':'Customer fixture','values':{'apiKey':'customer-secret','mode':1},'consent':True}
        self.assertTrue(m.handle(self.call,data)['created'])
        self.assertEqual([op[0] for op in self.ops][-3:],['/api/v1/indexer/test','/api/v1/indexer','/api/v1/indexer'])
        self.assertEqual(self.ops[-2][1]['fields'][0]['value'],'customer-secret')
        self.assertEqual(self.ops[-3][1]['appProfileId'],7)
        self.assertEqual(self.ops[-2][1]['appProfileId'],7)
        with self.assertRaises(ValueError):m.handle(self.call,data)
        with self.assertRaises(ValueError):m.handle(self.call,{**data,'name':'Other','values':{'internal':'overwrite'}})
        with self.assertRaises(ValueError):m.handle(self.call,{**data,'name':'Other','consent':False})
    def test_failed_test_never_creates(self):
        def fail(path,data=None):
            if path.endswith('/test'):raise ValueError('fixture')
            return self.call(path,data)
        self.assertEqual(m.handle(fail,{'action':'add','id':self.id,'name':'Customer fixture','values':{},'consent':True})['state'],'test_failed')
        self.assertFalse(self.installed)
        self.assertEqual(m.handle(fail,{'action':'add','id':self.id,'name':'Customer fixture','values':{},'consent':True})['reason'],'Provider rejected the test or did not respond')

    def test_required_metadata_and_installed_test(self):
        self.row['fields'][0].update(required=True,value='')
        self.assertTrue(m.handle(self.call,{'action':'fields','id':self.id})['fields'][0]['required'])
        with self.assertRaises(ValueError):m.handle(self.call,{'action':'add','id':self.id,'name':'Fixture','values':{},'consent':True})
        self.installed=[{'id':2,'name':'Existing','enable':True}]
        self.assertTrue(m.handle(self.call,{'action':'test-installed','indexer_id':2})['tested'])

    def test_resolve_live_application_profile(self):
        self.row['appProfileId']=0
        self.assertEqual(m.app_profile(self.call,self.row),7)
        self.row['appProfileId']=99
        self.assertEqual(m.app_profile(self.call,self.row),7)
        profiles=lambda path:[{'id':8,'name':'Other'},{'id':7,'name':'Standard'}]
        self.assertEqual(m.app_profile(profiles,{'appProfileId':8}),8)
        self.assertEqual(m.app_profile(profiles,{'appProfileId':0}),7)
        with self.assertRaises(ValueError):
            m.app_profile(lambda path:[],self.row)
        with self.assertRaises(ValueError):
            m.app_profile(lambda path:[{'id':3,'name':'A'},{'id':4,'name':'B'}],self.row)
        self.assertEqual(m.app_profile(lambda path:[{'id':23,'name':'Custom'}],self.row),23)

    def test_missing_profile_prevents_test_and_creation(self):
        def missing(path,data=None):
            if path=='/api/v1/appprofile':return []
            return self.call(path,data)
        with self.assertRaisesRegex(ValueError,'No Prowlarr application profile'):
            m.handle(missing,{'action':'add','id':self.id,'name':'Fixture','values':{},'consent':True})
        self.assertFalse(self.installed)
        self.assertFalse(any(path.endswith('/test') for path,_ in self.ops))
