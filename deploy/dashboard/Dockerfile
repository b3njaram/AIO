FROM python:3.13-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e
# Upgrade only the reported runtime libraries using signed stable Alpine packages.
RUN set -eu; \
    . /etc/os-release; test "$ID" = alpine; \
    if grep -Eq '(^|/)edge(/|$)' /etc/apk/repositories; then exit 1; fi; \
    before="$(awk '/^P:/ {print substr($0,3)}' /lib/apk/db/installed | sort -u)"; \
    apk add --no-cache --upgrade 'libcrypto3>=3.5.9-r2' 'libssl3>=3.5.9-r2' 'zlib>=1.4-r0' 'busybox>=1.37.0-r32' 'busybox-binsh>=1.37.0-r32' 'ssl_client>=1.37.0-r32' 'sqlite-libs>=3.54.1-r1'; \
    for pkg in $before; do apk info -e "$pkg" >/dev/null; done; \
    for spec in libcrypto3=3.5.9-r2 libssl3=3.5.9-r2 zlib=1.4-r0 busybox=1.37.0-r32 busybox-binsh=1.37.0-r32 ssl_client=1.37.0-r32 sqlite-libs=3.54.1-r1; do \
        pkg="${spec%%=*}"; floor="${spec#*=}"; \
        actual="$(awk -v pkg="$pkg" '/^P:/ {name=substr($0,3)} /^V:/ && name==pkg {print substr($0,3); exit}' /lib/apk/db/installed)"; \
        test -n "$actual"; \
        case "$(apk version -t "$actual" "$floor")" in "="|">") ;; *) exit 1;; esac; \
        printf 'Dashboard security package %s %s (minimum %s)\n' "$pkg" "$actual" "$floor"; \
    done; \
    python -B -c 'import ssl,zlib; context=ssl.create_default_context(); assert context.verify_mode==ssl.CERT_REQUIRED; data=b"dashboard-security-fixture"; assert zlib.decompress(zlib.compress(data))==data'
RUN python -m pip uninstall -y setuptools wheel msgpack urllib3 pip && rm -rf /root/.cache/pip
WORKDIR /app
COPY --chmod=0644 server.py index.html home.svg manifest.webmanifest /app/
USER 65534:65534
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 CMD ["python","-B","-c","import urllib.request; r=urllib.request.urlopen(\"http://127.0.0.1:8080/healthz\",timeout=3); assert r.status==200 and r.read()==b\"ok\\n\""]
CMD ["python","-B","/app/server.py"]
