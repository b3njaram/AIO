"""Versioned AIO-only patches to pinned upstream customer checkouts."""
import json
from pathlib import Path
VERSION=8
def secure_movie_cookies(instance):
    path=Path(instance)/'sources/movies/backend/auth.js'
    old="httpOnly: true, sameSite: 'lax'"
    source=path.read_text()
    if source.count(old)!=2:raise ValueError('Unexpected pinned StreamHub cookie options')
    path.write_text(source.replace(old,"secure: process.env.JOBBI_PRIVATE_HTTPS === 'true', "+old))

def apply(instance,repo,version=VERSION):
    if version not in (1,2,3,4,5,6,7,8):raise ValueError('Unsupported customer patch version')
    if repo=='movies':
        p=Path(instance)/'sources/movies/backend/db.js'
        old="INSERT INTO profiles (user_id, name, avatar, kids) VALUES (?, ?, 0, 0)"
        new="INSERT INTO profiles (user_id, name, avatar, kids, max_age) VALUES (?, ?, 0, 0, 18)"
        s=p.read_text()
        if s.count(old)!=1:raise ValueError('Unexpected pinned StreamHub default profile SQL')
        p.write_text(s.replace(old,new))
    if version>=2 and repo=='navidrome':
        p=Path(instance)/'sources/navidrome/jobbi-music/server/android-update.js'
        if 'export async function androidLatest(){' not in p.read_text():raise ValueError('Unexpected upstream Android release module')
        # No personal release feed or network request in the commercial edition.
        p.write_text("export function findAndroidRelease(){return {available:false};}\nexport async function androidLatest(){return {available:false,reason:'Use a compatible client or contact your server administrator for optional native builds.'};}\n")
    if version>=3 and repo=='movies':secure_movie_cookies(instance)

    if version>=4 and repo=='navidrome':normalize_playlist_visibility(instance)
    if version>=5:runtime_build(instance,repo)
    if version>=6 and repo=='navidrome':music_security(instance)
    if version>=7 and repo=='navidrome':music_security_followup(instance)
    if version>=8 and repo=='navidrome':music_security_minimatch(instance)


def normalize_playlist_visibility(instance):
    # Navidrome v0.64.2 Playlist.Public uses json:"public,omitempty".
    # Only normalize authenticated full playlist objects, not missing or minimal objects.
    p=Path(instance)/'sources/navidrome/jobbi-music/server/index.js'
    source=p.read_text()
    anchor="  return data;\n}\nconst route = handler"
    new="""  // Navidrome omits a false public flag in its full JSON playlist response.
  // Owner is present on full playlist objects and absent on minimal clients.
  const fullPlaylist = p => {
if(p && typeof p.id==='string' && typeof p.owner==='string' && p.owner.trim()
   && !Object.hasOwn(p,'public')) p.public=false;
  };
  if(name==='getPlaylist') fullPlaylist(data.playlist);
  if(name==='getPlaylists') for(const p of data.playlists?.playlist||[]) fullPlaylist(p);
  return data;
}
const route = handler"""
    if source.count(anchor)!=1:raise ValueError('Unexpected pinned Subsonic response adapter')
    p.write_text(source.replace(anchor,new))


def migrate(instance,pins,previous):
    """Advance an already patched checkout without reapplying prior migrations."""
    if previous not in (2,3,4,5,6,7,8):raise ValueError('Unsupported source migration')
    if previous<3 and 'movies' in pins:secure_movie_cookies(instance)
    if previous<4 and 'navidrome' in pins:normalize_playlist_visibility(instance)
    if previous<5:
        for repo in pins:runtime_build(instance,repo)
    if previous<6 and 'navidrome' in pins:music_security(instance)
    if previous<7 and 'navidrome' in pins:music_security_followup(instance)
    if previous<8 and 'navidrome' in pins:music_security_minimatch(instance)


NODE_BASE='node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a'
REMOVE_BUILD_TOOLS='RUN rm -rf /usr/local/lib/node_modules /opt/yarn* /root/.npm && rm -f /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack /usr/local/bin/yarn /usr/local/bin/yarnpkg && node --version'
def runtime_build(instance,repo):
    """Modify only the exact pinned customer Dockerfile; keep old patch versions reproducible."""
    if repo=='navidrome':
        p=Path(instance)/'sources/navidrome/jobbi-music/Dockerfile'
        source=p.read_text()
        anchor='USER node\nEXPOSE 3131'
        if source.count('FROM node:22-alpine')!=2 or source.count(anchor)!=1:raise ValueError('Unexpected music build source')
        source=source.replace('FROM node:22-alpine','FROM '+NODE_BASE).replace(anchor,REMOVE_BUILD_TOOLS+'\n'+anchor)
    elif repo=='movies':
        p=Path(instance)/'sources/movies/backend/Dockerfile'
        source=p.read_text()
        anchor='RUN apk add --no-cache python3 make g++ ffmpeg'
        install='RUN npm install --omit=dev'
        if source.count('FROM node:20-alpine')!=1 or source.count(anchor)!=1 or source.count(install)!=1:raise ValueError('Unexpected StreamHub build source')
        source=source.replace('FROM node:20-alpine','FROM '+NODE_BASE).replace(anchor,'RUN apk add --no-cache ffmpeg && apk add --no-cache --virtual .jobbi-build-deps python3 make g++').replace(install,install+' && apk del .jobbi-build-deps\n'+REMOVE_BUILD_TOOLS+'\nRUN node -e "const DB=require(\\x27better-sqlite3\\x27);new DB(\\x27:memory:\\x27).close()"'.replace('\\x27',"'"))
    else:raise ValueError('Unknown source repository')
    p.write_text(source)

def music_security(instance):
    """Upgrade only the pinned appliance music runtime and ZIP dependency."""
    root=Path(instance)/'sources/navidrome/jobbi-music'
    manifest=root/'package.json'
    source=root/'server/collection-download.js'
    docker=root/'Dockerfile'
    package=json.loads(manifest.read_text())
    if package.get('dependencies',{}).get('archiver')!='^7.0.1':
        raise ValueError('Unexpected pinned archiver dependency')
    js=source.read_text()
    old_import="import archiver from 'archiver';"
    old_factory="archiver('zip',{zlib:{level:0},forceZip64:true})"
    if js.count(old_import)!=1 or js.count(old_factory)!=1:
        raise ValueError('Unexpected pinned ZIP implementation')
    recipe=docker.read_text()
    anchor='FROM '+NODE_BASE+'\nENV NODE_ENV=production'
    if recipe.count(anchor)!=1 or recipe.count(REMOVE_BUILD_TOOLS)!=1:
        raise ValueError('Unexpected music runtime Dockerfile')
    # Keep the existing signed Alpine repositories; no edge or unsigned packages.
    # APK refuses the build if a required stable version cannot be resolved.
    patch="RUN ! grep -Eq '(^|/)edge(/|$)' /etc/apk/repositories && apk add --no-cache --upgrade 'libcrypto3>=3.5.9-r1' 'libssl3>=3.5.9-r1' 'zlib>=1.4-r0'"
    # Exercise the real streaming module as part of every image build.
    # The check uses a synthetic audio stream, not customer music or accounts.
    smoke="""RUN node --input-type=module -e "import {ZipArchive} from 'archiver'; import {Readable} from 'node:stream'; import assert from 'node:assert/strict'; const archive=new ZipArchive({zlib:{level:0},forceZip64:true}); const chunks=[]; const done=new Promise((resolve,reject)=>{archive.on('data',c=>chunks.push(c));archive.on('end',resolve);archive.on('error',reject);archive.on('warning',reject)}); archive.append(Readable.from([Buffer.from('jobbi-security-fixture')]),{name:'track.flac'}); await Promise.all([archive.finalize(),done]); const zip=Buffer.concat(chunks); assert.equal(zip.readUInt32LE(0),0x04034b50);assert.ok(zip.includes(Buffer.from('jobbi-security-fixture')));assert.ok(zip.includes(Buffer.from('track.flac')))" """
    # The dependency upgrade follows Archiver 8's documented named ZIP constructor.
    package['dependencies']['archiver']='8.0.0'
    manifest.write_text(json.dumps(package,indent=2)+'\n')
    source.write_text(js.replace(old_import,"import {ZipArchive} from 'archiver';").replace(old_factory,"new ZipArchive({zlib:{level:0},forceZip64:true})"))
    docker.write_text(recipe.replace(anchor,'FROM '+NODE_BASE+'\n'+patch+'\nENV NODE_ENV=production').replace(REMOVE_BUILD_TOOLS,smoke.strip()+'\n'+REMOVE_BUILD_TOOLS))

def music_security_followup(instance):
    """Preserve version-six recovery while upgrading the remaining dependencies."""
    root=Path(instance)/'sources/navidrome/jobbi-music'
    manifest=root/'package.json'
    docker=root/'Dockerfile'
    package=json.loads(manifest.read_text())
    if package.get('dependencies',{}).get('archiver')!='8.0.0':
        raise ValueError('Unexpected Archiver version for security follow-up')
    overrides=package.setdefault('overrides',{})
    if 'readdir-glob' in overrides:
        raise ValueError('Unexpected existing readdir-glob override')
    # Scope the major-version override to the actual vulnerable consumer.
    overrides['readdir-glob']={'minimatch':'11.0.9'}
    recipe=docker.read_text()
    old="RUN ! grep -Eq '(^|/)edge(/|$)' /etc/apk/repositories && apk add --no-cache --upgrade 'libcrypto3>=3.5.9-r1' 'libssl3>=3.5.9-r1' 'zlib>=1.4-r0'"
    new="RUN ! grep -Eq '(^|/)edge(/|$)' /etc/apk/repositories && apk add --no-cache --upgrade 'libcrypto3>=3.5.9-r2' 'libssl3>=3.5.9-r2' 'zlib>=1.4-r0' 'busybox>=1.37.0-r32' 'busybox-binsh>=1.37.0-r32' 'ssl_client>=1.37.0-r32'"
    if recipe.count(old)!=1 or recipe.count(REMOVE_BUILD_TOOLS)!=1:
        raise ValueError('Unexpected version-six music Dockerfile')
    # Verify the production dependency resolved by readdir-glob, not just a
    # package installed at a different location. Exercise actual glob ZIP
    # selection, including exclusion of a nonmatching file.
    smoke="""RUN npm ls --omit=dev minimatch && node --input-type=module -e "import {ZipArchive} from 'archiver'; import {createRequire} from 'node:module'; import fs from 'node:fs'; import os from 'node:os'; import path from 'node:path'; import assert from 'node:assert/strict'; const require=createRequire(import.meta.url); const consumer=createRequire(require.resolve('readdir-glob')); const mm=consumer('minimatch'); assert.equal(mm.minimatch('track.flac','*.flac'),true); assert.equal(mm.minimatch('ignore.txt','*.flac'),false); assert.equal(consumer.resolve('minimatch'),require.resolve('minimatch')); assert.equal(JSON.parse(fs.readFileSync('/app/node_modules/minimatch/package.json','utf8')).version,'11.0.9'); const dir=fs.mkdtempSync(path.join(os.tmpdir(),'jobbi-glob-')); try{fs.writeFileSync(path.join(dir,'track.flac'),'jobbi-glob-fixture');fs.writeFileSync(path.join(dir,'ignore.txt'),'not selected'); const archive=new ZipArchive({zlib:{level:0}}); const chunks=[];const done=new Promise((resolve,reject)=>{archive.on('data',c=>chunks.push(c));archive.on('end',resolve);archive.on('error',reject);archive.on('warning',reject)});archive.glob('*.flac',{cwd:dir});await Promise.all([archive.finalize(),done]);const zip=Buffer.concat(chunks);assert.ok(zip.includes(Buffer.from('track.flac')));assert.ok(zip.includes(Buffer.from('jobbi-glob-fixture')));assert.ok(!zip.includes(Buffer.from('ignore.txt')))}finally{fs.rmSync(dir,{recursive:true,force:true})}" """
    verify="""RUN set -eu; for spec in libcrypto3=3.5.9-r2 libssl3=3.5.9-r2 zlib=1.4-r0 busybox=1.37.0-r32 busybox-binsh=1.37.0-r32 ssl_client=1.37.0-r32; do pkg="${spec%%=*}"; floor="${spec#*=}"; actual="$(awk -v pkg="$pkg" '/^P:/ {name=substr($0,3)} /^V:/ && name==pkg {print substr($0,3); exit}' /lib/apk/db/installed)"; test -n "$actual"; case "$(apk version -t "$actual" "$floor")" in "="|">") ;; *) exit 1;; esac; done"""
    manifest.write_text(json.dumps(package,indent=2)+'\n')
    docker.write_text(recipe.replace(old,new).replace(REMOVE_BUILD_TOOLS,verify+'\n'+smoke.strip()+'\n'+REMOVE_BUILD_TOOLS))

def music_security_minimatch(instance):
    """Patch CVE-2026-141514 with the same-major fix; preserve v7 exact restore."""
    root=Path(instance)/'sources/navidrome/jobbi-music'
    manifest=root/'package.json'
    docker=root/'Dockerfile'
    package=json.loads(manifest.read_text())
    recipe=docker.read_text()
    old="version,'11.0.9'"
    if (package.get('overrides',{}).get('readdir-glob')!={'minimatch':'11.0.9'} or
            recipe.count(old)!=1 or "archive.glob('*.flac'" not in recipe):
        raise ValueError('Unexpected prior minimatch contract')
    package['overrides']['readdir-glob']['minimatch']='11.0.10'
    manifest.write_text(json.dumps(package,indent=2)+'\n')
    docker.write_text(recipe.replace(old,"version,'11.0.10'"))
