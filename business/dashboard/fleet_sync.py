"""Idempotent local, read-only Fleet inventory integration for authenticated Business."""
import datetime as dt
from pathlib import Path
import sqlite3
from contextlib import closing
import uuid

def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS fleet_links(
        fleet_id INTEGER PRIMARY KEY, order_id TEXT UNIQUE REFERENCES orders(id),
        client TEXT NOT NULL, location TEXT NOT NULL, sold TEXT NOT NULL,
        support INTEGER NOT NULL, warranty INTEGER NOT NULL, services TEXT NOT NULL,
        release TEXT NOT NULL, serial TEXT NOT NULL, market TEXT, total INTEGER,
        removed TEXT, synced TEXT NOT NULL)""")

def inventory(path):
    # Never accept a browser-supplied filename or open the production database in a demo.
    uri=Path(path).expanduser().resolve(strict=True).as_uri()+'?mode=ro'
    with closing(sqlite3.connect(uri,uri=True,timeout=5)) as source:
        source.row_factory=sqlite3.Row
        source.execute('PRAGMA query_only=ON')
        source.execute('BEGIN')
        cols={r[1] for r in source.execute('PRAGMA table_info(appliances)')}
        removed='a.removed' if 'removed' in cols else 'NULL'
        sales=source.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fleet_sales'").fetchone()
        amounts='s.market,s.total' if sales else 'NULL AS market,NULL AS total'
        join=' LEFT JOIN fleet_sales s ON s.appliance=a.id' if sales else ''
        return [dict(r) for r in source.execute(f'''SELECT a.id,a.client,a.location,a.sold,a.support,a.warranty,
            a.services,a.release,a.serial,{amounts},{removed} AS removed FROM appliances a{join}''')]

def sync(db,path):
    rows=inventory(path)
    now=dt.datetime.now(dt.timezone.utc).isoformat()
    db.execute('BEGIN IMMEDIATE')
    try:
        for r in rows:
            # Check source validity before creating a financial record.
            dt.date.fromisoformat(r['sold'])
            if not (0<=r['support']<=120 and 0<=r['warranty']<=120):
                raise ValueError('Invalid coverage')
            market,total=r['market'],r['total']
            if market not in ('US','MX') or type(total) is not int or not 0<total<=99999999900:
                market=total=None
            db.execute("""INSERT INTO fleet_links(fleet_id,client,location,sold,support,warranty,services,release,serial,market,total,removed,synced)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(fleet_id) DO UPDATE SET
                client=excluded.client,location=excluded.location,sold=excluded.sold,support=excluded.support,
                warranty=excluded.warranty,services=excluded.services,release=excluded.release,serial=excluded.serial,
                market=excluded.market,total=excluded.total,removed=excluded.removed,synced=excluded.synced""",
                (r['id'],r['client'],r['location'],r['sold'],r['support'],r['warranty'],r['services'],r['release'],r['serial'],market,total,r['removed'],now))
            linked=db.execute('SELECT order_id FROM fleet_links WHERE fleet_id=?',(r['id'],)).fetchone()[0]
            if not linked and not r['removed'] and total:
                # A matching legacy customer may already have a paid order. Do not guess.
                legacy=db.execute("""SELECT 1 FROM order_details d WHERE lower(trim(d.label))=lower(trim(?))
                    AND NOT EXISTS(SELECT 1 FROM fleet_links f WHERE f.order_id=d.order_id)""",(r['client'],)).fetchone()
                if legacy:
                    continue
                ref='FLEET-'+str(r['id'])
                if db.execute('SELECT 1 FROM orders WHERE id=?',(ref,)).fetchone():
                    ref='FLEET-'+uuid.uuid4().hex
                db.execute('INSERT INTO orders VALUES(?,?,?,?)',(ref,market,total,r['sold']))
                db.execute('INSERT INTO order_details VALUES(?,?,?,?,?,?,?)',(ref,r['client'],'accepted',None,r['support'],'customer',''))
                db.execute('UPDATE fleet_links SET order_id=? WHERE fleet_id=?',(ref,r['id']))
        db.commit()
    except Exception:
        db.rollback()
        raise

def rows(db):
    return [dict(r) for r in db.execute('SELECT * FROM fleet_links ORDER BY removed IS NOT NULL,client,fleet_id')]

def attach(db,fleet_id,order_id):
    with db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM orders WHERE id=?',(order_id,)).fetchone():
            raise ValueError('Order not found')
        if db.execute('SELECT 1 FROM fleet_links WHERE order_id=?',(order_id,)).fetchone():
            raise ValueError('Order already linked')
        if db.execute('UPDATE fleet_links SET order_id=? WHERE fleet_id=? AND order_id IS NULL AND removed IS NULL',(order_id,fleet_id)).rowcount!=1:
            raise ValueError('Appliance already linked or unavailable')
    return {'ok':True}
