'use strict';
const $=id=>document.getElementById(id);let es=false;try{es=localStorage.getItem('jobbi-dashboard-lang')==='es'}catch{}let token='',state,selected,busy=false,current='',failedApps=[],tailnetBusy=false,tailnetState=null,tailnetPoll=null,finishing=false;const tr=(en,sp)=>es?sp:en;
const names={all:'All supported accounts',music:'Jobbi Music',movies:'StreamHub',photos:'Immich',files:'Nextcloud',tasks:'Vikunja',monitor:'Uptime Kuma',passwords:'Vaultwarden'};const appName=a=>a==='all'?tr('All supported accounts','Todas las cuentas compatibles'):names[a];const tailnetLabels={NeedsLogin:['Sign-in required','Se requiere iniciar sesión'],Running:['Connected','Conectado'],NoState:['Not connected','Sin conexión'],Stopped:['Stopped','Detenido'],Starting:['Connecting','Conectando'],NeedsMachineAuth:['Device approval required','Se requiere aprobar el dispositivo'],Unavailable:['Unavailable','No disponible'],Unknown:['Unknown','Desconocido']};
async function api(path,data){const r=await fetch('/api/'+path,{method:data===undefined?'GET':'POST',headers:{Authorization:'Bearer '+token,...(data===undefined?{}:{'Content-Type':'application/json','X-Jobbi-Setup':'1'})},...(data===undefined?{}:{body:JSON.stringify(data)})});if(!r.ok){const err=Error('setup');err.httpStatus=r.status;throw err;}return r.json()}
function text(id,en,sp){$(id).textContent=tr(en,sp)}
function clearPassword(){$('password').value='';$('confirm').value=''}
function render(){
 document.documentElement.lang=es?'es':'en';text('lang','Español','English');text('title','Set up your home','Configura tu hogar');text('lead','One private session. Your accounts stay on your server.','Una sesión privada. Tus cuentas permanecen en tu servidor.');text('unlockTitle','Unlock setup','Desbloquear configuración');text('codeLabel','Setup code','Código de configuración');text('unlockButton','Continue','Continuar');text('usernameLabel','Owner username','Usuario propietario');text('emailLabel','Owner email','Correo del propietario');text('passwordLabel','New or existing password','Contraseña nueva o existente');text('confirmLabel','Confirm password','Confirma contraseña');text('finish',state?.lan?'Finish and open home':'Close setup session',state?.lan?'Finalizar y abrir inicio':'Cerrar sesión de configuración');text('nextNote',state?.lan&&!state.owner_console?'Generate the initial Owner Tools password before finishing.':'Finish setup and open your private Home dashboard.',state?.lan&&!state.owner_console?'Genera la contraseña inicial de las herramientas del propietario antes de finalizar.':'Finaliza la configuración y abre tu panel privado de Home.');
 if(!state)return;renderOptions();$('progress').max=state.apps.length||1;$('progress').value=state.done.length;$('progressText').textContent=state.done.length+' / '+state.apps.length+' '+tr('account steps completed','pasos de cuenta completados')+(current?' · '+tr('Configuring ','Configurando ')+appName(current)+'…':'');
 $('steps').replaceChildren();for(const app of [...(state.apps.some(a=>a!=='passwords'&&!state.done.includes(a))?['all']:[]),...state.apps]){const b=document.createElement('button');b.type='button';b.textContent=(state.done.includes(app)?'✓ ':'')+(app==='all'?tr('Set up all','Configurar todas'):appName(app));b.disabled=busy||state.done.includes(app);b.setAttribute('aria-current',app===selected?'step':'false');b.onclick=()=>{selected=app;clearPassword();render()};$('steps').append(b)}
 $('finish').disabled=busy||tailnetBusy||finishing||(state.lan&&(state.done.length!==state.apps.length||!state.owner_console));for(const id of ['email','password','confirm'])$(id).disabled=busy;$('accountForm').hidden=!selected||state.done.includes(selected);if($('accountForm').hidden)return;
 $('appTitle').textContent=appName(selected);const vault=selected==='passwords';$('passwordFields').hidden=vault;for(const id of ['password','confirm'])$(id).required=!vault;
 $('username').disabled=busy||selected==='music';if(selected==='music')$('username').value=state.music_username;
 if(selected==='all'){text('createButton','Create / verify all accounts','Crear / verificar todas las cuentas');text('appHelp','One password for supported apps; unique passwords are safer. Music uses the configured username '+state.music_username+'. Existing accounts are not reset. Vaultwarden remains separate.','Una contraseña para las aplicaciones compatibles; se recomiendan contraseñas únicas. Música usa '+state.music_username+'. No se restablecen cuentas existentes. Vaultwarden es separado.');$('createButton').disabled=busy;return;}
 text('createButton',vault?'Invite owner':'Verify account',vault?'Invitar propietario':'Verificar cuenta');text('appHelp',vault?'Create your master password only in the native encrypted client.':'If the account already exists, enter its current password. Setup does not intentionally reset it.',vault?'Crea tu contraseña maestra solo en el cliente cifrado nativo.':'Si ya existe la cuenta, usa su contraseña actual. No se restablece intencionalmente.');
 $('createButton').disabled=busy;
}
function renderOptions(){
 const visible=state?.lan&&state.done.length===state.apps.length;$('optional').hidden=!visible;if(!visible)return;
 text('optionalTitle','Optional services','Servicios opcionales');text('dnsPasswordLabel','Separate Pi-hole admin password (12+ letters, numbers or ._!@%+-)','Contraseña independiente de Pi-hole (12+ letras, números o ._!@%+-)');text('consentText','I authorize these services and will download or share only content I have permission to use.','Autorizo estos servicios y solo descargaré o compartiré contenido permitido.');text('activateOptions','Activate selected services','Activar servicios seleccionados');text('connectTailnet','Connect my own account','Conectar mi propia cuenta');text('refreshTailnet','Refresh connection','Actualizar conexión');text('tailnetLink','Authorize Tailscale','Autorizar Tailscale');
 text('ownerTitle','Owner management','Administración del propietario');text('ownerHelp','Required to finish setup. Generate a one-time password for Owner Tools. Sign in as owner, then choose your own username and password.','Es necesario para finalizar. Genera una contraseña de un solo uso para las herramientas del propietario. Inicia sesión como propietario y después elige tu propio usuario y contraseña.');text('ownerCreate','Generate initial password','Generar contraseña inicial');$('ownerCreate').disabled=busy||!!state.owner_console;$('ownerState').textContent=state.owner_console?tr('Owner access configured. Save the initial password; use it once, then choose your own.','Acceso configurado. Guarda la contraseña inicial; úsala una vez y elige la tuya.'):'';
 renderIndexers();
 const options=state.options||{};for(const [id,key] of [['optSoulseek','soulseek'],['optInvidious','invidious'],['optDns','dns']]){const e=$(id);if(options[key])e.checked=false;e.disabled=busy||!!options[key]||(!state.apps.includes('music')&&key!=='dns')}
 $('dnsPasswordRow').hidden=!$('optDns').checked;$('dnsPassword').required=$('optDns').checked;$('dnsPassword').disabled=busy;
 $('activateOptions').disabled=busy;$('optConsent').disabled=busy;$('recheckOptions').disabled=busy||!Object.keys(options).length;text('recheckOptions','Recheck installed services','Volver a comprobar servicios');
 $('optionalStatus').textContent=Object.entries(options).map(([k,v])=>k+': '+tr({ready:'service probe passed',review:'needs review',starting:'starting'}[v]||v,{ready:'prueba aprobada',review:'requiere revisión',starting:'iniciando'}[v]||v)).join(' · ');
 const entries=Object.entries(options),settled=entries.filter(([,v])=>v==='ready'||v==='review').length,ready=entries.filter(([,v])=>v==='ready').length;const progress=$('optionalProgress');progress.hidden=!entries.length;progress.max=entries.length||1;progress.value=settled;$('optionalDetail').textContent=entries.length?`${settled} / ${entries.length} ${tr('service checks completed','comprobaciones completadas')} · ${ready} ${tr('ready','listos')}`:'';
 text('fleetTitle','JobbiSoft Support (optional)','Soporte de JobbiSoft (opcional)');
 text('fleetHelp','Share system health, installed services and release information with your technician. Personal files and passwords are not shared. No remote shell or update access is enabled.','Comparte el estado del sistema, servicios instalados y versión con tu técnico. No se comparten archivos personales ni contraseñas. No se habilita acceso remoto ni actualizaciones.');
 text('fleetCodeLabel','One-time invitation from JobbiSoft','Invitación de un solo uso de JobbiSoft');text('fleetConsentText','I authorize health reporting to JobbiSoft.','Autorizo el envío del estado del sistema a JobbiSoft.');
 text('fleetEnable','Enable reporting','Activar informes');text('fleetDisable','Disable reporting','Desactivar informes');
 const fs=state.fleet_agent||'disabled';$('fleetForm').hidden=fs==='enabled';$('fleetDisable').hidden=fs==='disabled';
 $('fleetEnable').disabled=busy;$('fleetDisable').disabled=busy;
 $('fleetState').textContent=tr({enabled:'Reporting enabled',pending:'Enrollment pending; retry with the same invitation',disabled:'Reporting disabled',review:'Configuration needs review'}[fs]||'Unknown',{enabled:'Informes activados',pending:'Inscripción pendiente; usa la misma invitación',disabled:'Informes desactivados',review:'Revisar configuración'}[fs]||'Desconocido');
 const t=tailnetState||state.tailnet||{};$('tailnetText').textContent=tr('Connection: ','Conexión: ')+(es?(tailnetLabels[t.state||'Unavailable']||tailnetLabels.Unknown)[1]:(t.state||'Unavailable'))+'. '+tr('Enrollment uses your own account. Review private route access before enabling.','La inscripción usa tu cuenta. Revisa el acceso antes de activarlo.');
 $('connectTailnet').disabled=tailnetBusy||finishing||['Running','Unavailable','NeedsMachineAuth'].includes(t.state);$('refreshTailnet').disabled=tailnetBusy||finishing;
 const link=$('tailnetLink');link.hidden=!t.url;if(t.url)link.href=t.url;else link.removeAttribute('href');
 const eligible=t.state==='Running'&&!!t.host&&Object.values(options).every(v=>v==='ready');$('tailnetFinish').hidden=!eligible;
 $('tailnetHost').textContent=t.host||'';text('tailnetConsentText','I own this tailnet, enabled HTTPS certificates, reviewed device access policy and approve private app routes. This disables Vaultwarden administration after invitation.','Soy propietario de esta red, activé certificados HTTPS, revisé permisos de dispositivos y autorizo rutas privadas. Esto desactiva la administración de Vaultwarden tras la invitación.');text('finishTailnetButton','Finish using private Tailscale HTTPS','Finalizar con HTTPS privado de Tailscale');$('tailnetConsent').disabled=busy||tailnetBusy||finishing;$('finishTailnetButton').disabled=busy||tailnetBusy||finishing||!eligible||!state.owner_console||!$('tailnetConsent').checked
}
let indexerFields=[],indexerTemplates=[];let optionalPolling=false;
function privacyLabel(k){return ({public:tr('Public','Público'),private:tr('Private','Privado'),semiprivate:tr('Semi-private','Semiprivado'),unknown:tr('Unknown','Desconocido')})[k]||tr('Unknown','Desconocido')}
function filterIndexers(){const select=$('indexerTemplate'),filter=$('indexerPrivacy').value;select.replaceChildren();const p=document.createElement('option');p.value='';p.textContent=tr('Choose provider','Selecciona proveedor');select.append(p);for(const row of indexerTemplates.filter(x=>filter==='all'||x.privacy===filter)){const o=document.createElement('option');o.value=row.id;o.textContent=row.name+' · '+row.protocol+' · '+privacyLabel(row.privacy);select.append(o)}$('indexerFields').replaceChildren();indexerFields=[];$('indexerName').value='';$('indexerConsent').checked=filter==='public';}
$('indexerPrivacy').onchange=()=>{filterIndexers();renderIndexers()};
function renderIndexers(){
 $('indexerPanel').hidden=!state.done.includes('movies');
 text('indexerTitle','Prowlarr indexers','Indexadores de Prowlarr');
 text('indexerHelp','Add only providers you are authorized to use. Credentials stay on this appliance.','Agrega solo proveedores autorizados. Las credenciales permanecen en este equipo.');
 text('indexerLoad','Load / refresh indexers','Cargar / actualizar indexadores');
 text('indexerPrivacyLabel','Access type','Tipo de acceso');for(const o of $('indexerPrivacy').options)o.textContent=o.value==='all'?tr('All','Todos'):privacyLabel(o.value);text('indexerTemplateLabel','Provider','Proveedor');text('indexerNameLabel','Name (required)','Nombre (obligatorio)');
 text('indexerConsentText','I am authorized to use this provider.','Tengo autorización para utilizar este proveedor.');
 text('indexerAdd','Test and add indexer','Probar y agregar indexador');text('indexerBulk','Test and add eligible public providers','Probar y agregar proveedores públicos compatibles');text('indexerCancel','Stop after current provider','Detener después del proveedor actual');$('advancedIndexerFields').querySelector('summary').textContent=tr('Advanced provider settings','Ajustes avanzados del proveedor');$('indexerBulk').hidden=$('indexerPrivacy').value!=='public';$('indexerBulk').disabled=busy;
 for(const id of ['indexerLoad','indexerPrivacy','indexerTemplate','indexerName','indexerConsent','indexerAdd'])$(id).disabled=busy;
 for(const el of $('indexerFields').querySelectorAll('input,select'))el.disabled=busy;
}
async function loadIndexers(){
 const result=await api('indexers',{action:'list'});indexerTemplates=result.templates;
 $('indexerInstalled').replaceChildren();$('indexerInstalled').append(document.createTextNode(tr('Installed: ','Instalados: ')+result.installed.length));for(const x of result.installed){const row=document.createElement('div');row.textContent=x.name+' · '+(x.enabled?tr('Enabled','Activo'):tr('Disabled','Desactivado'))+' ';if(Number.isInteger(x.id)){const b=document.createElement('button');b.type='button';b.textContent=tr('Test','Probar');b.onclick=async()=>{if(busy)return;busy=true;render();try{const s=await api('indexers',{action:'test-installed',indexer_id:x.id});text('indexerStatus',s.tested?x.name+': test passed':x.name+': test failed',s.tested?x.name+': prueba aprobada':x.name+': prueba fallida')}catch{text('indexerStatus','Test unavailable.','Prueba no disponible.')}finally{busy=false;render()}};row.append(b)}$('indexerInstalled').append(row)}
 filterIndexers();$('indexerForm').hidden=false;
}
$('indexerLoad').onclick=async()=>{if(busy)return;busy=true;render();try{await loadIndexers();$('indexerStatus').textContent=''}catch{text('indexerStatus','Prowlarr not ready. Check local movie setup.','Prowlarr no está listo. Revisa la configuración de películas.')}finally{busy=false;render()}};
$('indexerTemplate').onchange=async()=>{
 const id=$('indexerTemplate').value;$('indexerFields').replaceChildren();indexerFields=[];$('indexerName').value='';if(!id||busy)return;
 busy=true;render();try{
 const result=await api('indexers',{action:'fields',id});indexerFields=result.fields;$('indexerName').value=indexerTemplates.find(x=>x.id===id)?.name||'';
 for(const field of indexerFields){const label=document.createElement('label');const caption=document.createElement('span');caption.className='field-caption';caption.textContent=field.label+(field.required===true&&!field.has_default?' *':'');label.append(caption);const el=document.createElement(field.type==='select'?'select':'input');
 if(field.type==='select'){const empty=document.createElement('option');empty.value='';empty.textContent=tr('Default','Predeterminado');el.append(empty);field.choices.forEach((choice,n)=>{const o=document.createElement('option');o.value=String(n);o.textContent=choice.label;el.append(o)})}
 else{el.type=({password:'password',number:'number',checkbox:'checkbox',url:'url'})[field.type]||'text';el.maxLength=1024;el.autocomplete='off'}
 el.required=field.required===true&&!field.has_default&&field.type!=='checkbox';el.dataset.field=field.name;if(field.type==='checkbox'){el.indeterminate=true;el.addEventListener('change',()=>{el.dataset.changed='1';el.indeterminate=false})}label.append(el);if(field.help){const info=document.createElement('button');info.type='button';info.className='field-info';info.textContent='ⓘ';info.setAttribute('aria-label',field.help);info.title=field.help;info.onclick=()=>info.classList.toggle('show-help');const help=document.createElement('span');help.className='field-tooltip';help.textContent=field.help;caption.append(info,help)}$('indexerFields').append(label)}$('advancedIndexerFields').open=indexerFields.some(f=>f.required===true&&!f.has_default);
 }catch{text('indexerStatus','Could not load provider fields.','No se pudo cargar el proveedor.')}finally{busy=false;render()}
};
$('indexerForm').onsubmit=async e=>{
 e.preventDefault();if(busy)return;const values={};for(const el of $('indexerFields').querySelectorAll('[data-field]')){const f=indexerFields.find(x=>x.name===el.dataset.field);if(f.type==='checkbox'){if(el.dataset.changed==='1')values[f.name]=el.checked}else if(el.value!==''){values[f.name]=f.type==='number'?Number(el.value):f.type==='select'?f.choices[Number(el.value)].value:el.value}if(el.type==='password')el.value=''}
 busy=true;render();try{text('indexerStatus','Testing provider…','Probando proveedor…');const result=await api('indexers',{action:'add',id:$('indexerTemplate').value,name:$('indexerName').value,values,consent:$('indexerConsent').checked});if(result.created){await loadIndexers();text('indexerStatus',result.name+': test passed and installation confirmed.',result.name+': prueba aprobada e instalación confirmada.')}else if(result.state==='test_failed'){$('indexerStatus').textContent=tr('Provider test failed: ','Prueba fallida: ')+(result.reason||tr('No response or invalid settings.','Sin respuesta o ajustes inválidos.'))}else{text('indexerStatus','Test passed but creation not confirmed. Refresh before retrying.','Prueba aprobada pero creación no confirmada. Actualiza antes de reintentar.')}}catch{text('indexerStatus','Indexer not confirmed. Refresh before retrying; verify credentials and provider access.','Indexador no confirmado. Actualiza antes de reintentar; verifica las credenciales.')}finally{for(const key of Object.keys(values))delete values[key];busy=false;$('indexerConsent').checked=false;render()}
};
$('optDns').onchange=()=>renderOptions();
$('optionalForm').onsubmit=async e=>{e.preventDefault();if(busy)return;const services=[['optSoulseek','soulseek'],['optInvidious','invidious'],['optDns','dns']].filter(([id])=>$(id).checked).map(([,key])=>key);if(!services.length||!$('optConsent').checked){text('status','Select services and authorize them.','Selecciona y autoriza los servicios.');return}const data={services,consent:true,dns_password:services.includes('dns')?$('dnsPassword').value:''};$('dnsPassword').value='';busy=true;render();text('status','Installing optional services. Keep this page open.','Instalando servicios opcionales. Mantén esta página abierta.');optionalPolling=true;const poll=setInterval(async()=>{if(!optionalPolling)return;try{const next=await api('status');if(optionalPolling){state=next;render()}}catch{}},3000);try{state=await api('options',data);text('status','Optional service results are shown above.','Los resultados aparecen arriba.')}catch{try{state=await api('status')}catch{}text('status','Optional setup interrupted. Existing accounts are retained.','Configuración interrumpida. Se conservan las cuentas.')}finally{optionalPolling=false;clearInterval(poll);data.dns_password='';busy=false;$('optConsent').checked=false;render()}};
$('recheckOptions').onclick=async()=>{if(busy)return;busy=true;render();try{state=await api('options-recheck',{});text('status','Existing service probes updated; no accounts changed.','Pruebas actualizadas; no se cambiaron cuentas.')}catch{text('status','Could not recheck services.','No se pudieron comprobar los servicios.')}finally{busy=false;render()}};
function stopTailnetPoll(){if(tailnetPoll!==null){clearTimeout(tailnetPoll);tailnetPoll=null}}
function scheduleTailnetPoll(){stopTailnetPoll();if(state&&!finishing&&(tailnetState?.url||tailnetState?.state==='NeedsMachineAuth')&&tailnetState.state!=='Running')tailnetPoll=setTimeout(()=>refreshTailnet(true),3000)}
function showTailnet(next){tailnetState=next;if(next.state==='Running'){text('tailnetNotice','Connected. Review private HTTPS access before finishing.','Conectado. Revisa el acceso HTTPS privado antes de finalizar.')}else if(next.url){text('tailnetNotice','Open Authorize Tailscale to sign in using your own account. This page will refresh automatically.','Abre Autorizar Tailscale e inicia sesión con tu cuenta. Esta página se actualizará automáticamente.')}else if(next.state==='NeedsMachineAuth'){text('tailnetNotice','Waiting for device approval in your Tailscale account.','Esperando aprobación del dispositivo en tu cuenta Tailscale.')}else{text('tailnetNotice','Not connected yet. Select Connect or Refresh to retry.','Todavía no conectado. Selecciona Conectar o Actualizar para reintentar.')}}
async function refreshTailnet(automatic=false){
 if(!state||finishing)return;if(tailnetBusy){if(automatic)scheduleTailnetPoll();return}
 tailnetBusy=true;render();
 try{showTailnet(await api('tailnet-status'))}
 catch{if(!automatic)text('tailnetNotice','Could not refresh Tailscale. Try again.','No se pudo actualizar Tailscale. Intenta de nuevo.')}
 finally{tailnetBusy=false;render();scheduleTailnetPoll()}
}
$('connectTailnet').onclick=async()=>{
 if(!state||tailnetBusy||finishing)return;stopTailnetPoll();tailnetBusy=true;render();
 text('tailnetNotice','Starting secure sign-in…','Iniciando sesión segura…');
 try{const result=await api('tailnet',{consent:true});showTailnet(result.tailnet)}
 catch{text('tailnetNotice','Tailscale sign-in could not start. Refresh and retry.','No se pudo iniciar sesión en Tailscale. Actualiza e intenta de nuevo.')}
 finally{tailnetBusy=false;render();scheduleTailnetPoll()}
};
$('tailnetConsent').onchange=()=>renderOptions();
$('finishTailnetButton').onclick=async()=>{if(busy||tailnetBusy||finishing||!state?.owner_console||!$('tailnetConsent').checked)return;finishing=true;stopTailnetPoll();busy=true;render();text('status','Configuring private HTTPS routes. Keep the setup page open.','Configurando rutas HTTPS privadas. Mantén abierta esta página.');try{const result=await api('finish-tailnet',{consent:true,host:(tailnetState||state.tailnet).host});token='';state=null;clearPassword();$('wizard').hidden=true;const link=$('finishedUrl');link.href=result.url;link.textContent=result.url;link.hidden=false;text('status','Private configuration complete. Open from an authorized Tailscale device; verify certificate and app access.','Configuración privada lista. Abre desde un dispositivo Tailscale autorizado; verifica certificado y aplicaciones.')}catch{text('status','Private setup failed or connection lost. Check the physical console. Do not repeat an unfinished transaction.','La configuración privada falló o se perdió la conexión. Revisa la consola física. No repitas una transacción incompleta.')}finally{finishing=false;busy=false;render()}};
$('refreshTailnet').onclick=()=>refreshTailnet();
$('lang').onclick=()=>{es=!es;try{localStorage.setItem('jobbi-dashboard-lang',es?'es':'en')}catch{}render()};
$('unlockForm').onsubmit=async e=>{e.preventDefault();token=$('code').value;$('code').value='';try{state=await api('status');tailnetState=state.tailnet||null;stopTailnetPoll();scheduleTailnetPoll();$('unlock').hidden=true;$('wizard').hidden=false;$('username').value=state.music_username||'owner';selected=state.apps.some(a=>a!=='passwords'&&!state.done.includes(a))?'all':state.apps.find(a=>!state.done.includes(a));$('status').textContent='';render()}catch{token='';text('status','Invalid or expired setup code.','Código inválido o vencido.')}};
$('accountForm').onsubmit=async e=>{
 e.preventDefault();if(busy)return;
 const data={username:$('username').value,email:$('email').value,password:$('password').value,confirm:$('confirm').value};
 if(selected!=='passwords'&&data.password!==data.confirm){text('status','Passwords do not match.','Las contraseñas no coinciden.');return}
 const queue=selected==='all'?state.apps.filter(a=>a!=='passwords'&&!state.done.includes(a)):[selected];
 busy=true;failedApps=[];clearPassword();render();
 try{
  for(const app of queue){
   current=app;render();text('status','Configuring '+appName(app)+'…','Configurando '+appName(app)+'…');
   try{
    state=await api('create',{...data,app});
   }catch(err){
    // A lost response does not prove failure. Reconcile with the authenticated server
    // before advancing. If even status is unavailable, stop and retain prior results.
    state=await api('status');
    if(!state.done.includes(app)){if(err.httpStatus!==400)throw err;failedApps.push(app);}
   }
   render();
  }
  selected=state.apps.find(a=>!state.done.includes(a));
  if(failedApps.length)$('status').textContent=tr('Needs individual review: ','Revisión individual: ')+failedApps.map(a=>appName(a)).join(', ');
  else text('status','Account steps completed. Functional acceptance is still required.','Pasos de cuenta completados. Faltan las pruebas funcionales.');
 }catch{text('status','Connection interrupted. Check the server and reopen setup to reconcile existing accounts.','Conexión interrumpida. Revisa el servidor y vuelve a abrir la configuración.')}
 finally{data.password='';data.confirm='';current='';clearPassword();busy=false;render()}
};
$('finish').onclick=async()=>{if(busy||tailnetBusy||finishing||(state?.lan&&!state.owner_console))return;finishing=true;stopTailnetPoll();render();try{const result=await api('finish',{});token='';state=null;clearPassword();$('wizard').hidden=true;if(result.gateway){text('status','Setup finished. The private dashboard is starting. Reopen this same address once the console reports ready.','Configuración terminada. El panel privado está iniciando. Abre esta dirección cuando la consola indique que está listo.')}else text('status','Setup session closed.','Sesión cerrada.')}catch{text('status','Close the local setup process in the terminal.','Cierra el proceso local en la terminal.')}finally{finishing=false;render()}};
render();

$('fleetForm').onsubmit=async e=>{e.preventDefault();if(busy||!$('fleetConsent').checked)return;const code=$('fleetCode').value.trim();$('fleetCode').value='';busy=true;render();text('fleetNotice','Connecting to JobbiSoft…','Conectando con JobbiSoft…');try{state=await api('fleet-support',{action:'enable',code,consent:true});text('fleetNotice','Reporting enabled. You can continue setup.','Informes activados. Puedes continuar.')}catch{text('fleetNotice','Enrollment not confirmed. Check the invitation and internet connection; you can continue without reporting.','Inscripción no confirmada. Revisa la invitación y conexión; puedes continuar sin informes.')}finally{busy=false;render()}};
$('fleetDisable').onclick=async()=>{if(busy)return;busy=true;render();try{state=await api('fleet-support',{action:'disable'});if(state.fleet_notice==='disabled_local_only')text('fleetNotice','Local reporting stopped. Ask JobbiSoft to revoke the server credential.','Informes locales detenidos. Solicita a JobbiSoft revocar la credencial.');else text('fleetNotice','Reporting disabled.','Informes desactivados.')}catch{text('fleetNotice','Could not confirm withdrawal. Review locally.','No se pudo confirmar la revocación. Revisa localmente.')}finally{busy=false;render()}};

$('ownerCreate').onclick=async()=>{if(busy)return;busy=true;render();try{const result=await api('owner-code',{});$('ownerCode').textContent=result.code;$('ownerCode').hidden=false;state.owner_console=true}catch{text('status','Could not create initial password.','No se pudo crear la contraseña inicial.')}finally{busy=false;render()}};

// The user explicitly confirms the public-provider batch. Each provider is tested
// separately; credential-required providers are skipped, and no failed test is installed.
let indexerBulkStop=false;
$('indexerCancel').onclick=()=>{indexerBulkStop=true;$('indexerCancel').disabled=true;};
$('indexerBulk').onclick=async()=>{
 if(busy||$('indexerPrivacy').value!=='public')return;
 if(!confirm(tr('Test public providers that you are authorized to use? Providers needing accounts or custom settings will be skipped.','¿Probar los proveedores públicos que tienes autorización para usar? Se omitirán los que requieran cuentas o ajustes personalizados.')))return;
 const ask=q=>api('indexers',q);const results=$('indexerResults');results.replaceChildren();
 busy=true;indexerBulkStop=false;$('indexerCancel').hidden=false;$('indexerCancel').disabled=false;render();
 let added=0,skipped=0,failed=0;
 const line=(name,message)=>{const e=document.createElement('p');e.textContent=name+' · '+message;results.append(e)};
 try{
  const initial=await ask({action:'list'});
  const installed=new Set(initial.installed.map(x=>x.name.toLowerCase()));
  const eligible=initial.templates.filter(x=>x.privacy==='public');
  for(const [n,row] of eligible.entries()){
   if(indexerBulkStop)break;
   $('indexerStatus').textContent=(n+1)+' / '+eligible.length+' · '+row.name;
   if(installed.has(row.name.toLowerCase())){skipped++;line(row.name,tr('Already installed','Ya instalado'));continue;}
   try{
    const data=await ask({action:'fields',id:row.id});
    if(data.fields.some(x=>x.type==='password'||(x.required===true&&!x.has_default))){skipped++;line(row.name,tr('Needs manual configuration','Requiere configuración manual'));continue;}
    const outcome=await ask({action:'add',id:row.id,name:row.name,values:{},consent:true});
    if(outcome.created){added++;installed.add(row.name.toLowerCase());line(row.name,tr('Added','Agregado'));}
    else{failed++;line(row.name,outcome.reason||tr('Not confirmed; check native Prowlarr','No confirmado; revisa Prowlarr'));}
   }catch{failed++;line(row.name,tr('Request failed; check Prowlarr','Solicitud fallida; revisa Prowlarr'));}
  }
  await loadIndexers();$('indexerPrivacy').value='public';filterIndexers();
  $('indexerStatus').textContent=tr('Added: ','Agregados: ')+added+tr(' · Skipped: ',' · Omitidos: ')+skipped+tr(' · Failed: ',' · Fallidos: ')+failed;
 }catch{$('indexerStatus').textContent=tr('Could not complete batch. Refresh installed providers.','No se pudo completar el lote. Actualiza los proveedores instalados.');}
 finally{busy=false;$('indexerCancel').hidden=true;render();}
};

;(()=>{const header=document.querySelector('header');if(!header)return;
 const button=document.createElement('button');button.type='button';button.id='themeToggle';header.append(button);
 let theme='system';try{theme=localStorage.getItem('jobbi-home-theme')||'system'}catch{}
 function apply(){if(theme==='system')delete document.documentElement.dataset.theme;else document.documentElement.dataset.theme=theme;
 const spanish=document.documentElement.lang==='es';
 button.textContent=theme==='system'?(spanish?'Tema: sistema':'Theme: system'):theme==='dark'?(spanish?'Tema: oscuro':'Theme: dark'):(spanish?'Tema: claro':'Theme: light');}
 button.onclick=()=>{theme=theme==='system'?'dark':theme==='dark'?'light':'system';try{localStorage.setItem('jobbi-home-theme',theme)}catch{}apply()};
 new MutationObserver(apply).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});apply();
})();
