// Run inside the installed Immich server. Credentials arrive only on stdin.
'use strict';
const fs = require('node:fs');
async function main() {
  const q = JSON.parse(fs.readFileSync(0, 'utf8'));
  const options = (method, data, token) => ({
    method, redirect: 'error', signal: AbortSignal.timeout(15000),
    headers: {'Content-Type': 'application/json', ...(token ? {Authorization: 'Bearer ' + token} : {})},
    ...(data ? {body: JSON.stringify(data)} : {})
  });
  const auth = await fetch('http://127.0.0.1:2283/api/auth/login',
    options('POST', {email: q.admin_email, password: q.admin_password}));
  if (!auth.ok) throw Error('Authentication failed');
  const session = await auth.json();
  if (typeof session.accessToken !== 'string' || !session.accessToken) throw Error('Missing session');
  const token = session.accessToken;
  try {
    if (session.isAdmin !== true) throw Error('Administrator required');
    if (q.action === 'list') {
      const response = await fetch('http://127.0.0.1:2283/api/admin/users', options('GET', null, token));
      if (!response.ok) throw Error('Listing failed');
      return {users: (await response.json()).map(u => ({username: u.name, email: u.email, isAdmin: u.isAdmin === true}))};
    }
    if (q.action !== 'create') throw Error('Unsupported operation');
    const admin = q.role === 'admin';
    const body = {name: q.name, email: q.email, password: q.password, isAdmin: admin, shouldChangePassword: true};
    const response = await fetch('http://127.0.0.1:2283/api/admin/users', options('POST', body, token));
    if (!response.ok) throw Error('Creation failed');
    const user = await response.json();
    if (user.email !== q.email || user.isAdmin !== admin) throw Error('Check created account');
    return {ok: true};
  } finally {
    const closed = await fetch('http://127.0.0.1:2283/api/auth/logout', options('POST', null, token));
    if (!closed.ok) throw Error('Check session revocation');
  }
}
main().then(value => process.stdout.write(JSON.stringify(value))).catch(() => {process.exitCode = 1;});
