import tempfile,unittest,sqlite3,threading,urllib.request,urllib.error,json,base64
from pathlib import Path
from unittest.mock import patch
import server,fleet_sync

def fixture(path):
    with sqlite3.connect(path) as db:
        db.executescript("""CREATE TABLE appliances(id INTEGER PRIMARY KEY,client TEXT,location TEXT,sold TEXT,support INTEGER,warranty INTEGER,services TEXT,release TEXT,serial TEXT,removed TEXT,secret TEXT);
        INSERT INTO appliances VALUES(1,'Fixture customer','Juarez','2026-01-01',6,12,'Music','1','S1',NULL,'never copy');
        INSERT INTO appliances VALUES(2,'Pending customer','Juarez','2026-01-01',6,12,'Music','1','S2',NULL,'never copy');
        CREATE TABLE fleet_sales(appliance INTEGER PRIMARY KEY,market TEXT,total INTEGER);
        INSERT INTO fleet_sales VALUES(1,'MX',150000);""")
class IntegrationTests(unittest.TestCase):
    def test_sync_preserves_financial_records_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(server,'HOME',Path(tmp)):
            path=Path(tmp)/'fleet.sqlite3';fixture(path)
            def sync():
                with server.db() as db:fleet_sync.sync(db,path)
            sync();sync()
            order=server.list_orders()[0]
            self.assertEqual(len(server.list_orders()),1)
            self.assertEqual(order['support_end'],'2026-07-01')
            self.assertEqual(order['due'],150000)
            self.assertEqual(order['fleet']['fleet_id'],1)
            self.assertNotIn('secret',order['fleet'])
            self.assertEqual(order['stage'],'accepted')
            p=server.payment({'id':order['id'],'kind':'deposit','amount':'100'})
            self.assertTrue(p['payment_id'].startswith('PAY-'))
            with sqlite3.connect(path) as source:
                source.execute("UPDATE appliances SET client='Updated customer',removed='2026-02-01' WHERE id=1")
                source.execute("UPDATE fleet_sales SET total=160000 WHERE appliance=1")
                source.execute("INSERT INTO fleet_sales VALUES(2,'US',50000)")
            sync();sync()
            orders={o['id']:o for o in server.list_orders()}
            self.assertEqual(len(orders),2)
            order=orders['FLEET-1']
            self.assertEqual(order['label'],'Updated customer')
            self.assertEqual(order['paid'],10000)
            self.assertEqual(order['total'],150000)
            self.assertTrue(order['price_review'])
            self.assertTrue(order['fleet']['removed'])
            self.assertEqual(orders['FLEET-2']['total'],50000)
            self.assertEqual(orders['FLEET-2']['paid'],0)
    def test_existing_manual_record_needs_explicit_link(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(server,'HOME',Path(tmp)):
            path=Path(tmp)/'fleet.sqlite3';fixture(path)
            order=server.save_order({'label':'Fixture customer','market':'MX','total':'1500'},True)['id']
            with server.db() as db:
                fleet_sync.sync(db,path)
                self.assertIsNone(fleet_sync.rows(db)[0]['order_id'])
                fleet_sync.attach(db,1,order)
                fleet_sync.sync(db,path)
            self.assertEqual(len(server.list_orders()),1)
            self.assertEqual(server.list_orders()[0]['fleet']['fleet_id'],1)

    def test_authenticated_workspace_and_demo_isolation(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(server,'HOME',Path(tmp)/'real'):
            path=Path(tmp)/'fleet.sqlite3';fixture(path)
            http=server.http.server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
            http.password='test-only-password';http.preview=False;http.fleet_db=str(path)
            http.allowed_origins=server.permitted_origins(http.server_port)
            t=threading.Thread(target=http.serve_forever,daemon=True);t.start()
            base='http://127.0.0.1:'+str(http.server_port)
            auth='Basic '+base64.b64encode(b'owner:test-only-password').decode()
            def workspace(headers={}):
                with urllib.request.urlopen(urllib.request.Request(base+'/api/workspace',headers=headers)) as response:
                    return json.load(response)
            try:
                with self.assertRaises(urllib.error.HTTPError) as exc:workspace()
                self.assertEqual(exc.exception.code,401)
                data=workspace({'Authorization':auth})
                self.assertEqual(data['fleet_status'],'connected')
                self.assertEqual(len(data['orders']),1)
                # Simulate independent no-login database with a misconfigured Fleet path.
                with patch.object(server,'HOME',Path(tmp)/'demo'):
                    http.preview=True
                    self.assertEqual(workspace(),{'fleet':[],'fleet_status':'demo','orders':[]})
            finally:
                http.shutdown();http.server_close();t.join()
