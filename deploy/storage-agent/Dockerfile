FROM node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a
# Apply signed stable Alpine security updates without changing runtime permissions.
RUN set -eu; \
    . /etc/os-release; test "$ID" = alpine; \
    if grep -Eq '(^|/)edge(/|$)' /etc/apk/repositories; then exit 1; fi; \
    before="$(awk '/^P:/ {print substr($0,3)}' /lib/apk/db/installed | sort -u)"; \
    apk add --no-cache --upgrade 'libcrypto3>=3.5.9-r2' 'libssl3>=3.5.9-r2' 'zlib>=1.4-r0' 'busybox>=1.37.0-r32' 'busybox-binsh>=1.37.0-r32' 'ssl_client>=1.37.0-r32'; \
    for pkg in $before; do apk info -e "$pkg" >/dev/null; done; \
    for spec in libcrypto3=3.5.9-r2 libssl3=3.5.9-r2 zlib=1.4-r0 busybox=1.37.0-r32 busybox-binsh=1.37.0-r32 ssl_client=1.37.0-r32; do \
        pkg="${spec%%=*}"; floor="${spec#*=}"; \
        actual="$(awk -v pkg="$pkg" '/^P:/ {name=substr($0,3)} /^V:/ && name==pkg {print substr($0,3); exit}' /lib/apk/db/installed)"; \
        test -n "$actual"; \
        case "$(apk version -t "$actual" "$floor")" in "="|">") ;; *) exit 1;; esac; \
        printf 'Storage agent security package %s %s (minimum %s)\n' "$pkg" "$actual" "$floor"; \
    done
RUN rm -rf /usr/local/lib/node_modules /opt/yarn* /root/.npm && rm -f /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack /usr/local/bin/yarn /usr/local/bin/yarnpkg && node --version

# Exercise the Node filesystem and compression runtime with disposable build data.
RUN node -e "const fs=require('node:fs');const os=require('node:os');const path=require('node:path');const assert=require('node:assert/strict');const z=require('node:zlib');const dir=fs.mkdtempSync(path.join(os.tmpdir(),'jobbi-storage-'));try{const file=path.join(dir,'snapshot.json');const data=Buffer.from(JSON.stringify({status:'ready',checkedAt:new Date().toISOString()}));fs.writeFileSync(file,data);assert.equal(fs.statSync(file).size,data.length);assert.equal(JSON.parse(fs.readFileSync(file,'utf8')).status,'ready');assert.deepEqual(z.gunzipSync(z.gzipSync(data)),data);require('node:tls').createSecureContext()}finally{fs.rmSync(dir,{recursive:true,force:true})}"

# Check a recent successful snapshot, rather than only the process existing.
HEALTHCHECK --interval=60s --timeout=5s --start-period=120s --retries=3 CMD ["node","-e","const fs=require('node:fs');const s=JSON.parse(fs.readFileSync(process.env.STORAGE_OUTPUT||'/stats/storage.json'));const age=Date.now()-Date.parse(s.checkedAt);const ms=Math.max(300000,Number(process.env.STORAGE_INTERVAL_MS)||1800000);if(s.status!=='ready'||!Number.isFinite(age)||age<0||age>2*ms+60000)process.exit(1)"]

# The runtime uses the appliance owner UID/GID, with a non-root standalone default.
USER 1000:1000
