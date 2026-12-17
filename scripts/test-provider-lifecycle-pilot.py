#!/usr/bin/env python3
"""Real owner-dispatched Invidious lifecycle using only disposable CI data.

This tests local application reachability, retained database state, provider
credentials, and coexistence. It deliberately does not qualify external video
search/playback, Soulseek login or real private HTTPS/ACL.
"""
import os
import sys
from pathlib import Path

from active_instance import env
from owner_management import handle
from service_lifecycle import checked_call, rows
from service_disabled import PROVIDERS, read as disabled
from service_retained import read as retained, image_id
from pilot_options import wait_ready


def main(i):
    if os.environ.get('GITHUB_ACTIONS')!='true' or i!=Path('/tmp/jobbi-provider/provider-fixture'):
        raise ValueError('Disposable CI fixture required')
    e=env(i)
    assert e['COMPOSE_PROFILES']=='music' and e['BIND_IP']=='127.0.0.1'
    def operation(action,**extra):
        return handle(i,{'action':action,'group':'invidious','consent':True,**extra})
    before=rows(i)
    assert wait_ready(lambda:before.get('jobbi-music',{}).get('running') and
                     __import__('service_configuration').test(e,'music')['state']=='reachable',attempts=60)
    assert operation('install-service',dns_password='')['state']=='installed'
    members=PROVIDERS['invidious']
    active=rows(i)
    assert set(active)==set(before)|members
    assert all(active[n]['id']==row['id'] for n,row in before.items())
    assert operation('test-service-connection')['state']=='reachable'
    result=operation('validate-service-configuration')
    assert result['state']=='validated',result.get('issues')
    overlay=i/'deployment/pilot-media.json'
    prior=overlay.read_bytes()
    images={n:image_id(active[n]['id']) for n in members}
    def sql(statement):
        return checked_call(i,'exec','-T','invidious-db','psql','-U','invidious','-d','invidious','-v','ON_ERROR_STOP=1','-Atc',statement)
    sql("CREATE TABLE jobbi_lifecycle_fixture (value text PRIMARY KEY); INSERT INTO jobbi_lifecycle_fixture VALUES ('retained')")
    assert operation('retire-service')['state']=='retired'
    assert 'invidious' in disabled(i)
    assert operation('uninstall-service')['state']=='uninstalled'
    assert not members&rows(i).keys()
    assert 'invidious' in retained(i) and overlay.read_bytes()==prior
    assert operation('reinstall-service')['state']=='reinstalled'
    current=rows(i)
    assert all(not current[n]['running'] and image_id(current[n]['id'])==images[n] for n in members)
    assert operation('restore-service')['state']=='restored'
    assert sql('SELECT value FROM jobbi_lifecycle_fixture').strip()=='retained'
    assert overlay.read_bytes()==prior
    assert operation('test-service-connection')['state']=='reachable'
    assert operation('validate-service-configuration')['state']=='validated'
    # Native app management remains available while a provider exists.
    catalog=handle(i,{'action':'service-catalog'})
    assert not catalog['blocked'] and catalog['existing_allowed']
    assert all(rows(i)[n]['id']==row['id'] for n,row in before.items())
    print('PASS actual Invidious owner install/disable/uninstall/reinstall/enable, exact images, DB data and credentials; no external playback qualification')


if __name__=='__main__':main(Path(sys.argv[1]).resolve())
