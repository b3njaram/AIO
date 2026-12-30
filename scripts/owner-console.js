var logRows=[], logGeneration=0, logLoading=false, logResult=null;
'use strict';
const $=id=>document.getElementById(id);let token='',es=false,busy=false,ownerName='owner',rememberOwner=true;const SESSION_KEY='jobbi-owner-session-v1';let updatesPage=location.pathname==='/updates'||location.hash==='#updates';document.body.classList.toggle('updates-workspace',updatesPage);let managementPage=location.pathname==='/management';document.body.classList.toggle('management-workspace',managementPage);let fleetState='disabled';
try{const locale=new URLSearchParams(location.search).get('lang');es=(locale||localStorage.getItem('jobbi-dashboard-lang'))==='es';if(locale==='es'||locale==='en')localStorage.setItem('jobbi-dashboard-lang',locale)}catch{}
const tr=(a,b)=>es?b:a;
const authMessages={'Too many attempts; wait one minute':'Demasiados intentos; espera un minuto','Incorrect username or password':'Usuario o contraseña incorrectos','Sign in required':'Inicia sesión','Session expired; sign in again':'Sesión vencida; inicia sesión de nuevo','Choose your own credentials first':'Primero elige tus propias credenciales','Choose a different password':'Elige una contraseña diferente','Operation failed or maintenance is busy. Check settings or contact support.':'No se pudo completar la operación o hay mantenimiento en curso. Revisa la configuración o contacta a soporte.'};
const authMessage=e=>es?(authMessages[e]||'No se pudo completar la operación.'):e;
$('ownerUsername').value=es?'propietario':'owner';$('ownerUsername').dataset.bootstrapDefault='1';$('ownerUsername').addEventListener('input',()=>delete $('ownerUsername').dataset.bootstrapDefault);
const text=(id,a,b)=>$(id).textContent=tr(a,b);
var fleetStanding={operations:[]};
const fleetOperationLabels={
 diagnostics:['System diagnostics','Diagnóstico del sistema'],
 'service-events':['Service event counts','Conteo de eventos del servicio'],
 'check-updates':['Check for updates','Buscar actualizaciones'],
 'host-status':['Host update status','Estado de actualización del equipo'],
 'host-activate':['Restart into pending host revision','Reiniciar en revisión pendiente'],
 'host-verify':['Verify installed host revision','Verificar revisión instalada'],
 'host-prepare-rollback':['Prepare host rollback','Preparar reversión del equipo'],
 restart:['Restart service','Reiniciar servicio'],
 'package-update':['Install approved package','Instalar paquete aprobado'],
 'vendor-update':['Install vendor update','Instalar actualización del proveedor'],
 backup:['Create backup','Crear respaldo']
};
const standingFleetOperations=['backup','diagnostics','service-events','check-updates','host-status','host-verify'];
const appPreferences={
 music:{label:['Catalog scan schedule','Frecuencia de escaneo del catálogo'],options:[['@every 5m','Every 5 minutes','Cada 5 minutos'],['15m','Every 15 minutes','Cada 15 minutos'],['1h','Hourly','Cada hora'],['6h','Every 6 hours','Cada 6 horas'],['24h','Daily','Diario']]},
 photos:{label:['Photo server log level','Nivel de registros del servidor de fotos'],options:[['log','Normal','Normal'],['warn','Warnings and errors','Advertencias y errores'],['error','Errors only','Solo errores']]},
 passwords:{label:['Server website icon downloads','Descarga de iconos web en el servidor'],options:[['false','Allow icon downloads','Permitir descargas'],['true','Disable downloads (privacy)','Desactivar descargas (privacidad)']]},
 tasks:{label:['Maximum task API page size','Máximo de elementos por página de API de tareas'],options:[['50','50','50'],['100','100','100'],['200','200','200']]},
 monitor:{label:['Monitoring log format','Formato de registros de monitoreo'],options:[['text','Text','Texto'],['json','JSON','JSON']]}
};
function render(){text('ownerNavigationLabel','Appliance','Servidor');text('ownerAccountLabel','Account','Cuenta');renderManagement();renderRecovery();renderIndexers();renderUpdates();renderHostUpdate();document.documentElement.lang=es?'es':'en';text('lang','Español','English');text('title',location.pathname==='/account'?'Account':location.pathname==='/storage'?'Storage Manager':managementPage?'Server management':updatesPage?'Application updates':'Owner tools',location.pathname==='/account'?'Cuenta':location.pathname==='/storage'?'Administrador de almacenamiento':managementPage?'Administración del servidor':updatesPage?'Actualizaciones de aplicaciones':'Herramientas del propietario');renderFleet();renderSshSupport();renderFleetMaintenance();renderSshProvision();renderGuidedSsh();$('updates').hidden=!updatesPage;text('ownerView','Owner tools','Herramientas del propietario');text('updateView','Updates','Actualizaciones');text('ownerUsernameLabel','Username','Usuario');text('codeLabel','Password','Contraseña');text('rememberOwnerLabel','Remember this device','Recordar este dispositivo');text('ownerLoginHelp','First sign-in? Use username owner and the one-time setup password.','¿Primer acceso? Usa el usuario propietario y la contraseña inicial de un solo uso.');text('login','Sign in','Iniciar sesión');text('logout','Sign out','Cerrar sesión');text('editOwnerCredentials','Account','Cuenta');text('ownerCredentialsTitle',location.pathname==='/account'?'Change sign-in':'Choose your owner credentials',location.pathname==='/account'?'Cambiar acceso':'Elige tus credenciales');text('supportPermissionsTitle','Support permissions','Permisos de soporte');text('supportPermissionsHelp','Optional. Authorize automatic Fleet setup and persistent technician access once. You can withdraw permission at any time.','Opcional. Autoriza una vez la configuración automática de Fleet y el acceso persistente del técnico. Puedes retirar el permiso en cualquier momento.');text('fleetAutoSupportLabel','Allow automatic technician access','Permitir acceso automático del técnico');text('routinePermissionsTitle','Routine maintenance authorization','Autorización de mantenimiento rutinario');text('ownerCredentialsHelp','Choose your own username and a password of at least 12 characters.','Elige tu usuario y una contraseña de al menos 12 caracteres.');text('newOwnerLabel','Username','Usuario');text('newOwnerPasswordLabel','New password','Nueva contraseña');text('confirmOwnerPasswordLabel','Confirm password','Confirmar contraseña');text('saveOwnerCredentials','Save credentials','Guardar credenciales');if($('ownerCredentials').dataset.initial==='1')text('cancelOwnerCredentials','Sign out','Cerrar sesión');else text('cancelOwnerCredentials','Cancel','Cancelar');text('tmdbTitle','StreamHub catalog','Catálogo de StreamHub');text('tmdbHelp','Get your TMDB v3 API key from your TMDB account. It is verified and stored privately on this server.','Obtén tu clave API v3 de TMDB. Se verifica y guarda de forma privada en este servidor.');text('keyLabel','API key (v3)','Clave API (v3)');text('save','Save and apply','Guardar y aplicar');text('soulHelp','Web username: jobbi-local. Reveal the generated web password below. This is not the Soulseek network account.','Usuario web: jobbi-local. Muestra la contraseña web generada. No es la cuenta de red Soulseek.');text('reveal','Reveal password','Mostrar contraseña');for(const id of ['login','save','reveal','logout'])$(id).disabled=busy;$('ownerHeaderContext').textContent=document.querySelector('.workspace-toolbar [aria-current=page]')?.textContent||$('title').textContent;}
function forgetSession(){for(const name of ['localStorage','sessionStorage']){try{window[name].removeItem(SESSION_KEY)}catch{}}}
function rememberSession(value){forgetSession();token=value;try{(rememberOwner?localStorage:sessionStorage).setItem(SESSION_KEY,value)}catch{}}
function savedSession(){try{const saved=localStorage.getItem(SESSION_KEY);if(saved){rememberOwner=true;return saved}rememberOwner=false;return sessionStorage.getItem(SESSION_KEY)||''}catch{return ''}}
async function request(path,data){const headers={'Content-Type':'application/json','X-Jobbi-Owner':'1'};if(token)headers.Authorization='Bearer '+token;return fetch(path,{method:'POST',headers,body:JSON.stringify(data),cache:'no-store'});}
async function api(data){const r=await request('/api/action',data);if(r.status===401){forgetSession();lockView();text('status','Session ended. Sign in again.','Sesión terminada. Inicia sesión de nuevo.')}if(!r.ok)throw Error('request');return r.json();}
async function auth(data){const r=await request('/api/auth',data);const result=await r.json();if(!r.ok){const e=Error(authMessage(result.error||'Sign-in failed'));e.status=r.status;throw e}return result;}

async function action(fn){if(busy)return;busy=true;render();try{await fn()}catch{text('status','Operation failed. Check your code, settings or connection.','Operación fallida. Revisa tu código, ajustes o conexión.')}finally{busy=false;render()}}
$('lang').onclick=async()=>{const initial=$('ownerUsername');if(!token&&initial.dataset.bootstrapDefault==='1')initial.value=es?'owner':'propietario';es=!es;try{localStorage.setItem('jobbi-dashboard-lang',es?'es':'en')}catch{}render();updateWorkspaceNav();if(managementPage&&token&&!$('tools').hidden){try{await refreshDiagnostics()}catch{text('managementNotice','Diagnostics unavailable.','Diagnósticos no disponibles.')}}};
async function openWorkspace(){const s=await api({action:'status'});$('unlock').hidden=true;$('tools').hidden=false;document.body.classList.add('authenticated-workspace');updateWorkspaceNav();if(location.pathname==='/account')void loadSupportPermissions();$('soulseek').hidden=!s.soulseek;fleetState=s.fleet_agent||'disabled';try{await fleetGrant({action:'grant-status'})}catch{};try{await refreshSshSupport()}catch{};text('status',s.tmdb?'TMDB key configured.':'No TMDB key configured.',s.tmdb?'Clave TMDB configurada.':'Sin clave TMDB.');$('indexerPanel').hidden=!s.prowlarr;try{await recoveryStatus()}catch{}try{await updateStatus()}catch{}const id=location.hash.slice(1);if(['tmdb','soulseek','updates','indexerPanel','recovery'].includes(id))$(id).scrollIntoView();if(managementPage){try{await loadManagement()}catch{text('managementNotice','Management unavailable.','Administración no disponible.')}}if(updatesPage){try{await loadUpdateCenter();await refreshHostUpdate()}catch{ text('releaseInfo','Update status unavailable.','No se pudo consultar el estado.') }}}
function showCredentials(initial){$('unlock').hidden=true;$('ownerCredentials').hidden=false;$('newOwner').value=ownerName;$('newOwnerPassword').value='';$('confirmOwnerPassword').value='';$('cancelOwnerCredentials').textContent=initial?tr('Sign out','Cerrar sesión'):tr('Cancel','Cancelar');$('ownerCredentials').dataset.initial=initial?'1':'0';}
async function enterOwner(result){ownerName=result.username;if(result.setup_required){showCredentials(true);text('status','Set your own password before using Owner Tools.','Elige tu contraseña antes de usar las herramientas.');return}await openWorkspace();}
$('unlock').onsubmit=e=>{e.preventDefault();if(busy)return;const username=$('ownerUsername').value,password=$('code').value;$('code').value='';busy=true;render();(async()=>{try{rememberOwner=$('rememberOwner').checked;const result=await auth({action:'login',username,password});rememberSession(result.token);await enterOwner(result)}catch(e){forgetSession();lockView();$('status').textContent=e.message||tr('Sign-in failed.','Error de acceso.')}finally{busy=false;render()}})()};

$('cancelOwnerCredentials').onclick=()=>{if($('ownerCredentials').dataset.initial==='1')$('logout').click();else {history.pushState(null,'','/');navigateWorkspace()}};
$('ownerCredentials').onsubmit=e=>{e.preventDefault();if(busy)return;const username=$('newOwner').value,password=$('newOwnerPassword').value;if(password!==$('confirmOwnerPassword').value){text('status','Passwords do not match.','Las contraseñas no coinciden.');return}busy=true;render();(async()=>{try{const result=await auth({action:'change',username,password});forgetSession();lockView();rememberSession(result.token);delete $('ownerUsername').dataset.bootstrapDefault;$('ownerUsername').value=result.username;await enterOwner(result);text('status','Owner credentials updated.','Credenciales actualizadas.')}catch(e){$('status').textContent=e.message}finally{busy=false;render()}})()};
function lockView(){token='';$('tools').before($('ownerCredentials'),$('supportPermissions'));$('ownerCredentials').hidden=true;$('ownerCredentials').reset();$('code').value='';serviceCatalog=null;$('serviceDns').value='';$('serviceSoulseekUsername').value='';$('serviceSoulseekPassword').value='';$('serviceConfigure').reset();$('serviceDnsSettings').reset();$('serviceNextcloudSettings').reset();$('serviceNextcloudCurrent').textContent='';clearServiceSettings();$('serviceGroup').replaceChildren();$('serviceLifecycleResult').textContent='';$('serviceProgress').textContent='';$('multiAccounts').reset();$('multiResults').replaceChildren();$('multiTargets').replaceChildren();$('musicAuth').value='';$('musicRows').replaceChildren();$('musicCreate').reset();$('vaultInvite').reset();$('vaultRows').replaceChildren();$('taskCreate').reset();$('taskRows').replaceChildren();$('sshPublic').value='';$('sshAssignment').value='';fleetMaintenanceRequest=null;fleetStanding={operations:[]};drawStandingChoices();$('fleetMaintenanceStatus').textContent='';renderFleetMaintenance();$('photoAccounts').reset();$('photoUsers').replaceChildren();$('accountPassword').value='';$('accountOtherPassword').value='';$('accountIncludeOther').checked=false;renderAccountTargets();$('accountUsername').value='';$('accountRows').replaceChildren();$('diagnosticsRows').replaceChildren();diagnosticTimeline=[];diagnosticService='';clearLiveLogs();$('diagnosticsLive').checked=false;$('diagnosticsTimeline').replaceChildren();$('diagnosticsTimelineTitle').textContent='';$('diagnosticsFilter').value='';$('diagnosticsSummary').textContent='';$('managementNotice').textContent='';sshSupportState={state:'unknown'};guidedSshState={phase:'none'};$('sshGuidedKeys').textContent='';$('sshGuidedTechnical').open=false;$('sshConsent').checked=false;$('fleetCode').value='';$('fleetConsent').checked=false;fleetState='disabled';$('key').value='';$('secret').textContent='';$('secret').hidden=true;$('tools').hidden=true;$('supportPermissions').hidden=true;document.body.classList.remove('authenticated-workspace');$('indexerForm').hidden=true;$('indexerFields').replaceChildren();$('indexerInstalled').replaceChildren();$('indexerStatus').textContent='';$('unlock').hidden=false;$('status').textContent=''}
$('logout').onclick=async()=>{try{if(token)await auth({action:'logout'})}catch{}finally{forgetSession();lockView();render()}};
$('tmdbForm').onsubmit=e=>{e.preventDefault();const key=$('key').value;$('key').value='';action(async()=>{text('status','Verifying and applying key…','Verificando y aplicando clave…');await api({action:'tmdb',key});text('status','Saved. Reload StreamHub.','Guardada. Recarga StreamHub.')})};
$('reveal').onclick=()=>action(async()=>{if(!$('secret').hidden){$('secret').textContent='';$('secret').hidden=true;return}const s=await api({action:'soulseek'});$('secret').textContent=s.username+' / '+s.password;$('secret').hidden=false});

async function indexerApi(request){return api({action:'indexers',request})}
let indexerFields=[],indexerTemplates=[];
function privacyLabel(k){return ({public:tr('Public','Público'),private:tr('Private','Privado'),semiprivate:tr('Semi-private','Semiprivado'),unknown:tr('Unknown','Desconocido')})[k]||tr('Unknown','Desconocido')}
function filterIndexers(){const select=$('indexerTemplate'),filter=$('indexerPrivacy').value;select.replaceChildren();const p=document.createElement('option');p.value='';p.textContent=tr('Choose provider','Selecciona proveedor');select.append(p);for(const row of indexerTemplates.filter(x=>filter==='all'||x.privacy===filter)){const o=document.createElement('option');o.value=row.id;o.textContent=row.name+' · '+row.protocol+' · '+privacyLabel(row.privacy);select.append(o)}$('indexerFields').replaceChildren();indexerFields=[];$('indexerName').value='';$('indexerConsent').checked=filter==='public';}
$('indexerPrivacy').onchange=()=>{filterIndexers();renderIndexers()};
function renderIndexers(){
 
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
 const result=await indexerApi({action:'list'});indexerTemplates=result.templates;
 $('indexerInstalled').replaceChildren();$('indexerInstalled').append(document.createTextNode(tr('Installed: ','Instalados: ')+result.installed.length));for(const x of result.installed){const row=document.createElement('div');row.textContent=x.name+' · '+(x.enabled?tr('Enabled','Activo'):tr('Disabled','Desactivado'))+' ';if(Number.isInteger(x.id)){const b=document.createElement('button');b.type='button';b.textContent=tr('Test','Probar');b.onclick=async()=>{if(busy)return;busy=true;render();try{const s=await indexerApi({action:'test-installed',indexer_id:x.id});text('indexerStatus',s.tested?x.name+': test passed':x.name+': test failed',s.tested?x.name+': prueba aprobada':x.name+': prueba fallida')}catch{text('indexerStatus','Test unavailable.','Prueba no disponible.')}finally{busy=false;render()}};row.append(b)}$('indexerInstalled').append(row)}
 filterIndexers();$('indexerForm').hidden=false;
}
$('indexerLoad').onclick=async()=>{if(busy)return;busy=true;render();try{await loadIndexers();$('indexerStatus').textContent=''}catch{text('indexerStatus','Prowlarr not ready. Check local movie setup.','Prowlarr no está listo. Revisa la configuración de películas.')}finally{busy=false;render()}};
$('indexerTemplate').onchange=async()=>{
 const id=$('indexerTemplate').value;$('indexerFields').replaceChildren();indexerFields=[];$('indexerName').value='';if(!id||busy)return;
 busy=true;render();try{
 const result=await indexerApi({action:'fields',id});indexerFields=result.fields;$('indexerName').value=indexerTemplates.find(x=>x.id===id)?.name||'';
 for(const field of indexerFields){const label=document.createElement('label');const caption=document.createElement('span');caption.className='field-caption';caption.textContent=field.label+(field.required===true&&!field.has_default?' *':'');label.append(caption);const el=document.createElement(field.type==='select'?'select':'input');
 if(field.type==='select'){const empty=document.createElement('option');empty.value='';empty.textContent=tr('Default','Predeterminado');el.append(empty);field.choices.forEach((choice,n)=>{const o=document.createElement('option');o.value=String(n);o.textContent=choice.label;el.append(o)})}
 else{el.type=({password:'password',number:'number',checkbox:'checkbox',url:'url'})[field.type]||'text';el.maxLength=1024;el.autocomplete='off'}
 el.required=field.required===true&&!field.has_default&&field.type!=='checkbox';el.dataset.field=field.name;if(field.type==='checkbox'){el.indeterminate=true;el.addEventListener('change',()=>{el.dataset.changed='1';el.indeterminate=false})}label.append(el);if(field.help){const info=document.createElement('button');info.type='button';info.className='field-info';info.textContent='ⓘ';info.setAttribute('aria-label',field.help);info.title=field.help;info.onclick=()=>info.classList.toggle('show-help');const help=document.createElement('span');help.className='field-tooltip';help.textContent=field.help;caption.append(info,help)}$('indexerFields').append(label)}$('advancedIndexerFields').open=indexerFields.some(f=>f.required===true&&!f.has_default);
 }catch{text('indexerStatus','Could not load provider fields.','No se pudo cargar el proveedor.')}finally{busy=false;render()}
};
$('indexerForm').onsubmit=async e=>{
 e.preventDefault();if(busy)return;const values={};for(const el of $('indexerFields').querySelectorAll('[data-field]')){const f=indexerFields.find(x=>x.name===el.dataset.field);if(f.type==='checkbox'){if(el.dataset.changed==='1')values[f.name]=el.checked}else if(el.value!==''){values[f.name]=f.type==='number'?Number(el.value):f.type==='select'?f.choices[Number(el.value)].value:el.value}if(el.type==='password')el.value=''}
 busy=true;render();try{text('indexerStatus','Testing provider…','Probando proveedor…');const result=await indexerApi({action:'add',id:$('indexerTemplate').value,name:$('indexerName').value,values,consent:$('indexerConsent').checked});if(result.created){await loadIndexers();text('indexerStatus',result.name+': test passed and installation confirmed.',result.name+': prueba aprobada e instalación confirmada.')}else if(result.state==='test_failed'){$('indexerStatus').textContent=tr('Provider test failed: ','Prueba fallida: ')+(result.reason||tr('No response or invalid settings.','Sin respuesta o ajustes inválidos.'))}else{text('indexerStatus','Test passed but creation not confirmed. Refresh before retrying.','Prueba aprobada pero creación no confirmada. Actualiza antes de reintentar.')}}catch{text('indexerStatus','Indexer not confirmed. Refresh before retrying; verify credentials and provider access.','Indexador no confirmado. Actualiza antes de reintentar; verifica las credenciales.')}finally{for(const key of Object.keys(values))delete values[key];busy=false;$('indexerConsent').checked=false;render()}
};

let recoveryReady=false,cutoverPending=false,cutoverRunning=false,managedDriveState=null;
function renderDrive(){text('driveTitle','Connect a backup drive','Conecta un disco de respaldo');text('driveHelp','Plug in a separate ext4 or XFS drive. Approve it once for automatic mounting. Existing files are not erased. Safely eject before unplugging.','Conecta un disco independiente ext4 o XFS. Apruébalo una vez para el montaje automático. No se borran los archivos. Expulsa antes de desconectar.');text('driveLabel','Detected eligible drives','Discos compatibles detectados');text('driveApprove','Use this drive','Usar este disco');text('driveEject','Safe eject','Expulsar con seguridad');const s=managedDriveState;const labels={mounted:tr('Approved drive mounted and ready','Disco aprobado, montado y listo'),disconnected:tr('Approved drive disconnected. Reconnect it to mount automatically.','Disco aprobado desconectado. Reconéctalo para montarlo automáticamente.'),not_selected:tr('Choose a detected drive. Blank or unsupported drives are not offered.','Elige un disco detectado. No se muestran discos vacíos o incompatibles.'),review:tr('Drive needs review. Do not unplug during backup.','El disco requiere revisión. No lo desconectes durante un respaldo.'),unavailable:tr('Automatic mount service unavailable on this installation.','Servicio de montaje automático no disponible en esta instalación.')};$('driveStatus').textContent=s?labels[s.state]||labels.review:'';$('driveApprove').disabled=busy||cutoverPending||!s?.available||!$('detectedDrive').value||!!(s.selected&&s.selected!==$('detectedDrive').value);$('driveEject').hidden=!s?.selected;$('driveEject').disabled=busy||cutoverPending||!s?.available;}
function renderRecovery(){renderDrive();
 text('replacementTitle','Replacement hardware','Equipo de reemplazo');
 text('replacementHelp','Verify the backup on the original appliance and save its name and SHA-256 separately. On the replacement, connect the approved backup drive and enter those saved values. The restored copy stays stopped for private network configuration and cutover.','Verifica el respaldo en el equipo original y guarda por separado su nombre y SHA-256. En el reemplazo, conecta el disco aprobado e ingresa los valores guardados. La copia permanece detenida hasta configurar la red privada y completar la migración.');
 text('replacementNameLabel','Original backup name','Nombre del respaldo original');text('replacementHashLabel','Original manifest SHA-256','SHA-256 del manifiesto original');
 text('replacementStage','Restore stopped copy','Restaurar copia detenida');$('replacementStage').disabled=busy||!recoveryReady||cutoverPending;
 text('recoveryTitle','Backup and recovery','Respaldo y recuperación');text('recoveryHelp','Select an independently mounted private disk. Backups contain passwords and personal files; use an encrypted disk. Backup briefly stops your apps. Restores are separate and left stopped.','Selecciona un disco privado independiente y montado. Los respaldos contienen contraseñas y archivos; usa un disco cifrado. El respaldo detiene las apps temporalmente. Las copias restauradas permanecen detenidas.');text('mountLabel','Backup disk','Disco de respaldo');text('mountRefresh','Refresh disks','Actualizar discos');text('mountSelect','Use selected disk','Usar disco seleccionado');text('backupNow','Back up now','Respaldar ahora');text('archiveLabel','Completed backup','Respaldo completado');text('verifyBackup','Verify backup','Verificar respaldo');text('restoreBackup','Restore separate copy','Restaurar copia separada');text('cutoverTitle','Restore to production','Restaurar a producción');text('cutoverHelp','Switch to a verified restored copy at the same private URLs. The original is retained. Changes made after the backup will not be in the restored copy.','Activa una copia verificada con las mismas URLs privadas. Se conserva el servidor original. Los cambios posteriores al respaldo no estarán en la copia.');text('candidateLabel','Restored copy','Copia restaurada');text('promoteCopy','Activate restored copy','Activar copia restaurada');text('rollbackCopy','Roll back to previous server','Volver al servidor anterior');for(const id of ['mountRefresh','mountSelect','backupNow','verifyBackup','restoreBackup'])$(id).disabled=busy||cutoverPending||(['backupNow','verifyBackup','restoreBackup'].includes(id)&&!recoveryReady);$('mountRefresh').disabled=busy;$('promoteCopy').disabled=busy||cutoverPending||cutoverRunning||!$('candidateSelect').value;$('rollbackCopy').disabled=busy||cutoverRunning}
async function recoveryApi(request){return api({action:'recovery',request})}
function options(id,rows,field,label){const select=$(id),old=select.value;select.replaceChildren();for(const row of rows){const opt=document.createElement('option');opt.value=row[field];opt.textContent=label(row);select.append(opt)}if([...select.options].some(x=>x.value===old))select.value=old}
function showRecovery(s){managedDriveState=s.drive_management||null;options('detectedDrive',managedDriveState?.drives||[],'id',x=>x.label+' · '+(x.size/1e9).toFixed(1)+' GB · '+x.filesystem+' · '+x.uuid_suffix);if(managedDriveState?.selected&&[...$('detectedDrive').options].some(x=>x.value===managedDriveState.selected))$('detectedDrive').value=managedDriveState.selected;recoveryReady=s.configured;cutoverPending=!!(s.cutover&&!['active','rolled-back'].includes(s.cutover.state));cutoverRunning=!!s.operation_running&&cutoverPending;options('candidateSelect',s.candidates||[],'name',x=>x.name+' · '+x.archive);$('rollbackCopy').hidden=!s.cutover||s.cutover.state==='rolled-back';$('productionStatus').textContent=tr('Production: ','Producción: ')+(cutoverPending?tr('Handoff requires completion or rollback','Cambio pendiente de completar o revertir'):s.production)+(s.cutover?' · '+s.cutover.state:'');options('backupMount',s.mounts,'id',x=>x.label+' · '+(x.free/1e9).toFixed(1)+' GB');options('archive',s.backups,'name',x=>x.name+' · '+(x.bytes/1e9).toFixed(1)+' GB');$('recoveryStatus').textContent=(s.configured?tr('Backup disk ready.','Disco listo.'):tr('No approved mounted backup disk.','Sin disco de respaldo aprobado.'))+(s.job?.state?' · '+s.job.kind+': '+s.job.state:'');renderRecovery();renderUpdates()}
async function recoveryStatus(){showRecovery(await recoveryApi({operation:'status'}))}
$('detectedDrive').onchange=renderDrive;
$('driveApprove').onclick=()=>{if(!confirm(tr('Approve and mount this existing filesystem as the backup destination? No files will be erased.','¿Aprobar y montar este sistema de archivos como destino de respaldo? No se borrarán archivos.')))return;action(async()=>{await recoveryApi({operation:'approve-drive',id:$('detectedDrive').value,consent:true});await recoveryStatus()})};
$('driveEject').onclick=()=>{if(!confirm(tr('Safely unmount this drive and forget its approval? You can approve it again later.','¿Desmontar este disco y olvidar la aprobación? Puedes aprobarlo de nuevo después.')))return;action(async()=>{await recoveryApi({operation:'eject-drive',consent:true});await recoveryStatus();text('driveStatus','Safely unmounted. You may unplug it.','Desmontado de forma segura. Puedes desconectarlo.')})};
$('mountRefresh').onclick=()=>action(recoveryStatus);
$('mountSelect').onclick=()=>action(async()=>showRecovery(await recoveryApi({operation:'select',mount:$('backupMount').value})));
$('backupNow').onclick=()=>{if(!confirm(tr('Back up all data and exact images? Apps will stop temporarily.','¿Respaldar todos los datos e imágenes? Las apps se detendrán temporalmente.')))return;action(async()=>{text('recoveryStatus','Backup running; keep this page open.','Respaldo en curso; mantén abierta esta página.');showRecovery(await recoveryApi({operation:'backup',consent:true}))})};
$('verifyBackup').onclick=()=>action(async()=>{const s=await recoveryApi({operation:'verify',backup:$('archive').value});text('recoveryStatus','Checksums verified: '+s.name+' · SHA-256 '+s.manifest,'Sumas verificadas: '+s.name+' · SHA-256 '+s.manifest)});
$('restoreBackup').onclick=()=>{if(!confirm(tr('Restore to a new stopped instance without overwriting the current server?','¿Restaurar a una instancia nueva detenida sin sobrescribir el servidor?')))return;action(async()=>{text('recoveryStatus','Restoring separate copy…','Restaurando copia separada…');showRecovery(await recoveryApi({operation:'restore',backup:$('archive').value,consent:true}))})};

async function runCutover(request){const poll=setInterval(()=>recoveryStatus().catch(()=>{}),2500);try{await recoveryApi(request);await recoveryStatus()}catch(e){try{await recoveryStatus()}catch{}throw e}finally{clearInterval(poll)}}
$('candidateSelect').onchange=renderRecovery;
$('promoteCopy').onclick=()=>{if(!confirm(tr('Activate the selected restore point? Apps will temporarily stop. Changes after the backup will not appear in production. The original is retained.','¿Activar el punto de restauración? Las apps se detendrán temporalmente. Los cambios posteriores al respaldo no aparecerán en producción. Se conserva el original.')))return;action(()=>runCutover({operation:'promote',candidate:$('candidateSelect').value,consent:true}))};
$('rollbackCopy').onclick=()=>{if(!confirm(tr('Return to the previous server? Confirm that no new customer writes will be lost or that you have reconciled them. Both data sets will be retained.','¿Volver al servidor anterior? Confirma que no se perderán cambios nuevos o que ya los has reconciliado. Se conservan ambos conjuntos de datos.')))return;action(()=>runCutover({operation:'rollback',consent:true}))};
let updatePlan=null,updateJob=null,appUpdateGroups=[],centerState=null;
const updateApi=request=>api({action:'updates',request});
function renderUpdates(){
 text('updateTitle','Keep your server up to date','Mantén tu servidor al día');
 text('updateMainTitle','Update all running services','Actualizar todos los servicios activos');
 text('updateMainHelp','One click refreshes the installed versions or installs a newer approved release. Disabled apps stay disabled.','Un clic actualiza las versiones instaladas o instala una versión aprobada más reciente. Las apps desactivadas siguen desactivadas.');
 text('updateAll','Update all','Actualizar todo');text('monthlyLabel','Check for updates automatically every month','Buscar actualizaciones automáticamente cada mes');
 text('monthlyHelp','Checks are automatic. You can install updates with one click.','La búsqueda es automática. Puedes instalar actualizaciones con un clic.');
 text('autoInstallLabel','Install approved updates automatically','Instalar actualizaciones aprobadas automáticamente');text('autoInstallHelp','May restart apps. Only compatible approved releases are installed automatically.','Puede reiniciar las apps. Solo se instalan automáticamente versiones aprobadas compatibles.');
 text('updateAdvancedLabel','Advanced updates and host software','Actualizaciones avanzadas y software del equipo');
 $('monthlyUpdates').checked=centerState?.enabled??true;$('monthlyUpdates').disabled=busy||!centerState;
 $('autoInstallUpdates').checked=centerState?.auto_install??false;$('autoInstallUpdates').disabled=busy||!centerState?.enabled;
 const when=centerState?.last_attempt?new Date(centerState.last_attempt*1000).toLocaleString(es?'es-MX':undefined):null;
 $('monthlyStatus').textContent=(!centerState?tr('Loading preferences…','Cargando preferencias…'):!centerState.enabled?tr('Automatic checks off','Búsqueda automática desactivada'):tr('Automatic checks on','Búsqueda automática activada'))+(when?' · '+tr('Last check: ','Última búsqueda: ')+when:'')+(centerState?.status==='partial'||centerState?.status==='failed'?' · '+tr('Some checks could not complete; try again when online.','Algunas búsquedas no terminaron; intenta de nuevo con conexión.'):'');
 $('updateAll').disabled=busy||!!updateJob?.running||!!updateJob?.pending||cutoverPending||!centerState;
 const summary=$('updateSummary');summary.replaceChildren();for(const app of appUpdateGroups){const row=document.createElement('div');row.className='update-row';const name=document.createElement('strong');name.textContent=app.name;const status=document.createElement('span');const update=app.state==='available'||app.vendor_state==='available'||app.upstream_newer;status.dataset.tone=update?'warning':app.state==='current'?'good':'neutral';status.textContent=update?tr('Update available','Actualización disponible'):app.state==='current'?tr('Up to date','Al día'):tr('Installed','Instalado');row.append(name,status);summary.append(row)}
 for(const src of centerState?.sources||[]){if(!src.newer)continue;const row=document.createElement('div');row.className='update-row';const name=document.createElement('strong');name.textContent=src.id==='movies'?'StreamHub':'Jobbi Music';const status=document.createElement('span');status.dataset.tone='warning';status.textContent=tr('New source revision • awaits approved package','Código nuevo • espera paquete aprobado');row.append(name,status);summary.append(row)}

 text('updateHelp','Update from JobbiSoft packages or directly from upstream vendors without waiting for a JobbiSoft release. Direct vendor updates replace local image patches and may require migrations. An independent backup and rollback copy are required.','Actualiza con paquetes JobbiSoft o directamente de los proveedores sin esperar una versión JobbiSoft. Las actualizaciones directas reemplazan parches locales y pueden requerir migraciones. Se requiere respaldo independiente y copia de recuperación.');
 text('refresh','Check now','Buscar ahora');text('installUpdate','Update all JobbiSoft packages','Actualizar todos los paquetes JobbiSoft');text('upstreamAll','Update all upstream apps','Actualizar todas las apps de proveedores');$('upstreamAll').disabled=busy||!!updateJob?.running||!!updateJob?.pending||cutoverPending||!recoveryReady||!appUpdateGroups.some(a=>a.vendor_services?.length);text('resumeUpdate','Recover interrupted update','Recuperar actualización interrumpida');
 const p=updatePlan,s=updateJob;
 if(!p)text('releaseInfo','No update check yet. Use Check now or leave monthly checks enabled.','Aún no hay búsqueda. Usa Buscar ahora o deja activada la búsqueda mensual.');if(p){const labels={available:tr('Update available','Actualización disponible'),current:tr('Up to date','Al día'),no_release:tr('Checking stable vendor and application versions','Comprobando versiones estables de proveedores y aplicaciones'),unknown:tr('Could not check the release feed','No se pudo consultar la fuente de versiones'),incompatible:tr('Release requires a reviewed migration','La versión requiere una migración validada'),services_unhealthy:tr('Restore service health before updating','Restablece los servicios antes de actualizar')};$('releaseInfo').textContent=tr('Installed: ','Instalado: ')+p.installed+' · '+(labels[p.state]||p.state)+(p.available?' · '+p.available:'')+(p.state==='available'?' · '+p.services.length+tr(' services',' servicios'):'')}
 const stages={unknown:tr('Unable to verify all update sources. Try again when online.','No se pudieron verificar todas las fuentes. Inténtalo de nuevo con conexión.'),review_required:tr('A newer version needs a compatible build to preserve local changes.','Una versión nueva necesita una compilación compatible para conservar cambios locales.'),complete_with_remaining:tr('Stable updates installed. Some components still require a compatible build or a successful check.','Actualizaciones estables instaladas. Algunos componentes aún necesitan una compilación compatible o una comprobación.'),idle:'',queued:tr('Starting update…','Iniciando actualización…'),current:tr('Up to date','Al día'),awaiting_release:tr('Checking trusted update sources.','Comprobando fuentes de actualización confiables.'),refreshing:tr('Preparing current approved images','Preparando imágenes aprobadas actuales'),refreshed:tr('Installed versions refreshed; no newer approved release was installed','Versiones instaladas actualizadas; no se instaló una versión aprobada nueva'),no_refresh:tr('No eligible running services to refresh','No hay servicios activos aptos para actualizar'),backup_required:tr('New release needs a verified recovery disk. Connect one in Recovery or keep using the current version.','La nueva versión requiere un disco de recuperación verificado. Conéctalo en Recuperación o conserva la versión actual.'),incompatible:tr('A reviewed migration is required','Se requiere una migración validada'),services_unhealthy:tr('Restore service health first','Restablece los servicios primero'),downloading:tr('Downloading approved images','Descargando imágenes aprobadas'),backing_up:tr('Creating fresh verified backup','Creando respaldo verificado'),restoring:tr('Restoring isolated staging instance','Restaurando instancia de prueba'),installing:tr('Installing new application images','Instalando imágenes nuevas'),activating:tr('Testing and activating new production version','Probando y activando la versión nueva'),complete:tr('Update complete','Actualización completada'),rolled_back:tr('Previous production restored','Producción anterior restaurada'),failed:tr('Update failed before activation','La actualización falló antes de activar'),review:tr('Interrupted update requires recovery or rollback','La actualización interrumpida requiere recuperación o reversión')};
 $('updateProgress').textContent=(s?stages[s.state]||s.state:'')+(s?.detail?' · '+s.detail:'')+(s?.tag?' · '+s.tag:'')+(p?.state==='available'&&!recoveryReady?' · '+tr('Connect an approved backup disk first.','Conecta primero un disco de respaldo aprobado.'):'');
 $('refresh').disabled=busy||!!s?.running||!!s?.pending||cutoverPending;
 $('installUpdate').disabled=busy||!!s?.running||!!s?.pending||cutoverPending||!recoveryReady||p?.state!=='available';
 $('resumeUpdate').hidden=!s?.pending||cutoverPending;$('resumeUpdate').disabled=busy||!!s?.running;
 renderAppUpdates();
}
async function updateStatus(){updateJob=await updateApi({action:'status'});renderUpdates()}
function showUpdateCenter(s){centerState=s;updatePlan=s.plan;appUpdateGroups=s.groups||[];renderUpdates()}
async function loadUpdateCenter(){showUpdateCenter(await updateApi({action:'center'}))}
async function checkUpdates(){try{await refreshHostUpdate()}catch{}showUpdateCenter(await updateApi({action:'check-all'}))}
$('monthlyUpdates').onchange=()=>{if(busy||!centerState)return;const enabled=$('monthlyUpdates').checked,previous=centerState;centerState={...centerState,enabled};action(async()=>{try{showUpdateCenter(await updateApi({action:'schedule',enabled}))}catch(e){centerState=previous;throw e}})};
$('autoInstallUpdates').onchange=()=>{if(busy||!centerState)return;const enabled=$('autoInstallUpdates').checked,previous=centerState;centerState={...centerState,auto_install:enabled};action(async()=>{try{showUpdateCenter(await updateApi({action:'auto-install',enabled}))}catch(e){centerState=previous;throw e}})};
$('refresh').onclick=()=>action(async()=>{await updateStatus();await checkUpdates()});
$('updateAll').onclick=()=>action(async()=>{updateJob=await updateApi({action:'update-all',consent:true});await updateStatus();renderUpdates()});
let updatePolling=false;
setInterval(async()=>{if(!token||!updatesPage||updatePolling||!updateJob?.running)return;updatePolling=true;try{await updateStatus();if(!updateJob?.running){await recoveryStatus();await loadUpdateCenter()}}catch{}finally{updatePolling=false}},2000);
$('installUpdate').onclick=()=>{if(!updatePlan||!confirm(tr('Install '+updatePlan.available+'? JobbiSoft will download the new images, take a fresh backup and briefly stop services during the update. The original is retained.','¿Instalar '+updatePlan.available+'? JobbiSoft descargará imágenes nuevas, creará un respaldo y detendrá temporalmente los servicios. Se conserva la instancia original.')))return;action(async()=>{const tag=updatePlan.available;const timer=setInterval(()=>updateStatus().catch(()=>{}),2000);try{await updateApi({action:'apply',tag,consent:true});updatePlan=null;await recoveryStatus();await checkUpdates()}finally{clearInterval(timer);await updateStatus().catch(()=>{});await recoveryStatus().catch(()=>{})}})};
$('resumeUpdate').onclick=()=>{if(!confirm(tr('Recover the interrupted update and restart the retained original if activation did not complete?','¿Recuperar la actualización interrumpida y reiniciar el original si no se completó la activación?')))return;action(async()=>{await updateApi({action:'resume',consent:true});await updateStatus();await recoveryStatus()})};
render();

function renderFleet(){text('fleetTitle','JobbiSoft Fleet','JobbiSoft Fleet');text('fleetHelp','Connect this appliance with a one-time invitation. Only health and service status are shared.','Conecta este equipo con una invitación de un solo uso. Solo se comparte el estado del sistema.');text('fleetCodeLabel','One-time enrollment invitation','Invitación de inscripción de un solo uso');text('fleetConsentText','Authorize health reporting','Autorizar informes del sistema');text('fleetEnable','Connect appliance','Conectar equipo');text('fleetDisable','Disconnect','Desconectar');$('fleetState').textContent=tr(fleetState==='enabled'?'Connected':fleetState==='pending'?'Enrollment pending':fleetState==='review'?'Review configuration':'Not connected',fleetState==='enabled'?'Conectado':fleetState==='pending'?'Inscripción pendiente':fleetState==='review'?'Revisar configuración':'No conectado');$('fleetForm').hidden=fleetState==='enabled';$('fleetDisable').hidden=fleetState==='disabled';$('fleetEnable').disabled=busy;$('fleetDisable').disabled=busy;}
$('fleetForm').onsubmit=e=>{e.preventDefault();const code=$('fleetCode').value.trim();$('fleetCode').value='';action(async()=>{const result=await api({action:'fleet',request:{action:'enable',code,consent:$('fleetConsent').checked}});fleetState=result.state;text('fleetNotice','Enrollment confirmed.','Inscripción confirmada.');});};
$('fleetDisable').onclick=()=>{if(!confirm(tr('Disconnect health reporting?','¿Desconectar informes?')))return;action(async()=>{const result=await api({action:'fleet',request:{action:'disable'}});fleetState='disabled';text('fleetNotice',result.state==='disabled_local_only'?'Local reporting stopped; ask support to revoke the remote credential.':'Reporting disabled.',result.state==='disabled_local_only'?'Informes locales detenidos; solicita la revocación remota.':'Informes desactivados.');});};

// The user explicitly confirms the public-provider batch. Each provider is tested
// separately; credential-required providers are skipped, and no failed test is installed.
let indexerBulkStop=false;
$('indexerCancel').onclick=()=>{indexerBulkStop=true;$('indexerCancel').disabled=true;};
$('indexerBulk').onclick=async()=>{
 if(busy||$('indexerPrivacy').value!=='public')return;
 if(!confirm(tr('Test public providers that you are authorized to use? Providers needing accounts or custom settings will be skipped.','¿Probar los proveedores públicos que tienes autorización para usar? Se omitirán los que requieran cuentas o ajustes personalizados.')))return;
 const ask=q=>indexerApi(q);const results=$('indexerResults');results.replaceChildren();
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

function renderAppUpdates(){const host=$('appUpdateCards');host.replaceChildren();for(const app of appUpdateGroups){const card=document.createElement('article');card.className='app-update-card';const h=document.createElement('h3');h.textContent=app.name;const p=document.createElement('p');p.textContent=tr('Appliance release: ','Versión del equipo: ')+app.installed;const upstream=document.createElement('p');upstream.textContent=tr('App version: ','Versión de app: ')+(app.upstream_installed||tr('Not reported','No informada'))+(app.upstream_latest?' · '+tr('Latest upstream: ','Última versión original: ')+app.upstream_latest:'');const state=document.createElement('p');state.textContent=app.state==='available'?tr('Update available: ','Actualización disponible: ')+app.available:app.state==='current'?tr('Up to date','Al día'):app.state==='no_release'?tr('Check stable sources','Consultar fuentes estables'):tr('Update unavailable','Actualización no disponible');const b=document.createElement('button');b.type='button';b.textContent=tr('Update application','Actualizar aplicación');b.disabled=busy||!!updateJob?.running||!!updateJob?.pending||cutoverPending||!recoveryReady;b.onclick=()=>{if(!confirm(tr('Update '+app.name+'? A fresh backup and short service interruption are required.','¿Actualizar '+app.name+'? Se requiere respaldo y una interrupción breve.')))return;action(async()=>{const timer=setInterval(()=>updateStatus().catch(()=>{}),2000);try{updateJob=await updateApi({action:'update-group',group:app.id,consent:true});await updateStatus()}finally{clearInterval(timer);await updateStatus().catch(()=>{});await recoveryStatus().catch(()=>{})}})};card.append(h,p,upstream,state);if(app.upstream_newer){const note=document.createElement('p');note.textContent=tr('New upstream version available.','Nueva versión original disponible.');card.append(note)}card.append(b);if(app.vendor_services?.length){const direct=document.createElement('button');direct.type='button';direct.textContent=app.id==='music'||app.id==='movies'?tr('Update vendor components','Actualizar componentes de proveedores'):tr('Update from upstream','Actualizar desde proveedor');direct.disabled=busy||!!updateJob?.running||!!updateJob?.pending||cutoverPending||!recoveryReady;direct.onclick=()=>runUpstream(app.id,app.name);const vendorStatus=document.createElement('p');vendorStatus.textContent=app.vendor_state==='current'?tr('Vendor images up to date','Imágenes del proveedor al día'):app.vendor_state==='available'?tr('Vendor images available','Imágenes del proveedor disponibles'):tr('Registry check unavailable; retry when online','Consulta del registro no disponible; vuelve a intentar');card.append(vendorStatus,direct);if(Object.keys(app.vendor_images||{}).length){const note=document.createElement('p');note.textContent=tr('Direct vendor image installed','Imagen directa del proveedor instalada');card.append(note)}}host.append(card)}}

function runUpstream(group,name){if(!confirm(tr('Update '+name+' directly from its vendors? This replaces local image patches, can involve schema migrations, and briefly stops the appliance. A backup and retained rollback copy will be created. Custom JobbiSoft apps and databases are not replaced.','¿Actualizar '+name+' directamente desde proveedores? Esto reemplaza parches locales, puede requerir migraciones e interrumpe brevemente el equipo. Se crea respaldo y copia de recuperación. No se reemplazan las apps propias de JobbiSoft ni las bases de datos.')))return;action(async()=>{const timer=setInterval(()=>updateStatus().catch(()=>{}),2000);try{await updateApi({action:'upstream',group,consent:true});await recoveryStatus();await checkUpdates()}finally{clearInterval(timer);await updateStatus().catch(()=>{});await recoveryStatus().catch(()=>{})}})}
$('upstreamAll').onclick=()=>runUpstream(null,tr('all upstream apps','todas las apps de proveedores'));

var sshSupportState={state:'unknown'};
function renderSshSupport(){
 const s=sshSupportState||{state:'unknown'},standing=s.state==='standing',active=s.state==='active',ready=s.state==='ready',verified=standing&&s.forward_confirmed===true;
 text('sshTitle','Remote access','Acceso remoto');text('sshHelp','Manage how JobbiSoft can connect to your appliance.','Administra cómo JobbiSoft puede conectarse a tu equipo.');
 text('sshAdminTitle','Remote administrator access','Acceso remoto de administrador');
 text('sshAdminHelp',standing?'Access is already authorized. You can revoke it at any time.':active?'End temporary diagnostics before granting administrator access.':'Authorize once for ongoing administration, including privileged commands and access to your data.',standing?'El acceso ya está autorizado. Puedes revocarlo en cualquier momento.':active?'Finaliza el diagnóstico temporal antes de autorizar administración.':'Autoriza una vez la administración continua, incluidos comandos privilegiados y acceso a tus datos.');
 text('sshStanding','Allow remote administrator access','Permitir acceso remoto de administrador');
 text('sshTemporaryTitle','Temporary diagnostics','Diagnóstico temporal');text('sshTemporaryHelp','Optional limited-time diagnostic access, without an administrator shell.','Acceso opcional de diagnóstico por tiempo limitado, sin terminal de administrador.');
 text('sshMinutesLabel','Duration (minutes)','Duración (minutos)');text('sshConsentText','I authorize this temporary SSH session.','Autorizo esta sesión SSH temporal.');text('sshStart','Start temporary session','Iniciar sesión temporal');
 text('sshStop',standing?'Revoke administrator access':'End temporary session',standing?'Revocar acceso de administrador':'Finalizar sesión temporal');
 text('sshRefresh','Refresh status','Actualizar estado');text('sshReconnect','Reconnect relay','Reconectar relé');
 const badge=standing?(verified?tr('Relay connected','Relé conectado'):s.running?tr('Connecting / unverified','Conectando / sin verificar'):tr('Relay offline','Relé desconectado')):active?tr('Temporary session','Sesión temporal'):ready?tr('Configured','Configurado'):s.state==='not_configured'?tr('Setup needed','Requiere configuración'):tr('Status unavailable','Estado no disponible');
 $('sshStatusBadge').textContent=badge;
 $('sshConnection').dataset.tone=verified?'good':standing?'warning':active||ready?'info':'neutral';
 $('sshAuthorization').textContent=standing?tr('Administrator authorized','Administrador autorizado'):active?tr('Diagnostics authorized','Diagnóstico autorizado'):tr('Administrator not authorized','Administrador no autorizado');
 $('sshState').textContent=(standing||ready||active)&&s.relay?tr('Relay: ','Relé: ')+s.relay:tr('Connection status from this appliance.','Estado de conexión de este equipo.');
 if(verified&&s.last_confirmed)$('sshState').textContent+=' · '+tr('Last confirmed: ','Última confirmación: ')+new Date(s.last_confirmed).toLocaleString(es?'es':'en');
 if(active&&s.expires)$('sshState').textContent+=' · '+tr('Ends: ','Finaliza: ')+s.expires;
 $('sshNext').textContent=standing?(verified?tr('Open the appliance in Fleet and refresh setup status to connect.','Abre el equipo en Fleet y actualiza el estado para conectarte.'):tr('Your approval is saved. Retry the relay connection, then refresh Fleet. Do not approve again or revoke access just to reconnect.','Tu autorización está guardada. Reconecta el relé y actualiza Fleet. No necesitas autorizar de nuevo ni revocar el acceso.')):active?tr('End this session when diagnostics are finished.','Finaliza esta sesión al terminar el diagnóstico.'):ready?tr('Choose administrator access or temporary diagnostics below.','Elige acceso de administrador o diagnóstico temporal abajo.'):tr('Ask your technician to request guided setup in Fleet, then check setup below.','Pide al técnico iniciar la configuración en Fleet y consulta abajo.');
 $('sshStanding').hidden=standing||active; $('sshStanding').disabled=busy||!ready||fleetState!=='enabled';
 $('sshTemporary').hidden=!ready; if(!ready)$('sshConsent').checked=false;
 $('sshStop').hidden=!active;$('sshStop').disabled=busy;
 $('sshReconnect').hidden=!standing||verified; $('sshReconnect').disabled=busy;
 $('sshStart').disabled=busy||!ready||fleetState!=='enabled'||!$('sshConsent').checked;
 $('sshRefresh').disabled=busy;
}
$('sshStanding').onclick=()=>action(async()=>{if(!confirm(tr('Allow JobbiSoft to remotely administer this appliance, including root commands and customer data, without asking each time? You can revoke access in Owner Tools.','¿Permitir a JobbiSoft administrar remotamente este equipo, incluidos comandos root y datos, sin pedir permiso cada vez? Puedes revocarlo aquí.')))return;sshSupportState=await api({action:'ssh_support',request:{action:'standing-enable',consent:true}});renderSshSupport()});
$('sshReconnect').onclick=()=>action(async()=>{if(!confirm(tr('Retry the already-authorized relay? This may interrupt an existing support connection. No keys or authorization will change.','¿Reconectar el relé ya autorizado? Podría interrumpir una conexión existente. No se cambiarán claves ni permisos.')))return;sshSupportState=await api({action:'ssh_support',request:{action:'standing-reconnect',consent:true}});renderSshSupport();text('status','Reconnect requested. Wait a minute, then refresh the connection status.','Reconexión solicitada. Espera un minuto y actualiza el estado.')});
async function refreshSshSupport(){sshSupportState=await api({action:'ssh_support',request:{action:'status'}});renderSshSupport()}
$('sshConsent').onchange=renderSshSupport;$('sshRefresh').onclick=()=>action(refreshSshSupport);$('sshStart').onclick=()=>action(async()=>{if(!$('sshConsent').checked)return;sshSupportState=await api({action:'ssh_support',request:{action:'start',minutes:Number($('sshMinutes').value),consent:true}});$('sshConsent').checked=false;renderSshSupport()});$('sshStop').onclick=()=>action(async()=>{if(sshSupportState?.state==='standing'&&!confirm(tr('Revoke ongoing JobbiSoft administrator access? Remote administration will stop until you authorize it again.','¿Revocar el acceso continuo de administrador? El mantenimiento remoto se detendrá hasta que lo autorices de nuevo.')))return;sshSupportState=await api({action:'ssh_support',request:{action:'stop'}});renderSshSupport()});

var hostUpdateState=null;
function renderHostUpdate(){const s=hostUpdateState||{};text('hostUpdateTitle','JobbiSoft host software','Software del equipo JobbiSoft');text('hostUpdateHelp','A signed package must be delivered to this appliance. Staging verifies its signature and compatibility. Restarting switches the host software and interrupts service.','Se requiere un paquete firmado en el equipo. Al prepararlo se verifican su firma y compatibilidad. El reinicio cambia el software e interrumpe el servicio.');text('hostUpdateRefresh','Refresh host version','Actualizar versión del equipo');$('hostUpdateInfo').textContent=s.installed?tr('Installed: ','Instalado: ')+s.installed.slice(0,12)+' · '+(s.phase==='staged'||s.phase==='rolling_back'?tr('Restart required','Reinicio requerido'):s.trust_configured?tr('Signed updates configured','Actualizaciones firmadas configuradas'):tr('Signing key not configured','Clave de firma sin configurar')):tr('Host updater not installed or status unavailable','Actualizador no instalado o estado no disponible');$('hostUpdateRefresh').disabled=busy;
 text('hostStage','Stage signed package','Preparar paquete firmado');
 text('hostRollback','Prepare rollback','Preparar reversión');
 text('hostReboot','Restart appliance','Reiniciar equipo');
 $('hostStage').hidden=!(s.trust_configured && s.package_available && ['idle','installed','rolled_back'].includes(s.phase));
 $('hostRollback').hidden=s.phase!=='installed';
 $('hostReboot').hidden=!['staged','rolling_back'].includes(s.phase);
 text('hostVerify','Verify after reboot','Verificar después del reinicio');
 $('hostVerify').hidden=!['installed','rolled_back'].includes(s.phase);
 for(const id of ['hostStage','hostRollback','hostReboot','hostVerify']) $(id).disabled=busy;
}
async function refreshHostUpdate(){$('hostVerification').textContent='';hostUpdateState=await api({action:'host_update_status'});renderHostUpdate()}
for(const [id,command] of [['hostStage','stage'],['hostRollback','rollback'],['hostReboot','reboot']]){
 $(id).onclick=()=>action(async()=>{
  if(!hostUpdateState || !confirm($(id).textContent+'?'))return;
  const {sequence,installed}=hostUpdateState;
  await api({action:'host_update',request:{command,sequence,installed,consent:true}});
  if(command==='reboot')text('status','Restart requested. Reconnect after startup.','Reinicio solicitado. Vuelve a conectarte al iniciar.');
  else await refreshHostUpdate();
 });
}
$('hostVerify').onclick=()=>action(async()=>{
 $('hostVerification').textContent='';
 const result=await api({action:'host_update_verify'});
 const summary=result.revision_matches && result.inventory_complete?tr('Revision and inventory verified','Revisión e inventario verificados'):tr('Revision or inventory needs review','Revisar revisión o inventario');
 $('hostVerification').textContent=summary+' · '+result.services.healthy+tr(' healthy',' saludables')+' · '+result.services.failed+tr(' failed',' con fallo')+' · '+result.services.unverified+tr(' unverified',' sin verificar')+' · '+result.at;
});
$('hostUpdateRefresh').onclick=()=>action(refreshHostUpdate);

var managementCaps={account_apps:[],restartable:[]};
const managementApi=q=>api({action:'management',request:q});
function renderManagement(){
 renderLogsLabels();renderBulkAccounts();renderServiceLifecycle();
 text('appPowerTitle','Installed applications','Aplicaciones instaladas');text('appStart','Start application','Iniciar aplicación');text('appStop','Stop application','Detener aplicación');
 $('appPowerGroup').setAttribute('aria-label',tr('Application','Aplicación'));$('appStart').disabled=busy;$('appStop').disabled=busy;
 for(const [id,en,sp] of [['photoAdminLabel','Administrator email','Correo del administrador'],['photoAuthLabel','Administrator password','Contraseña del administrador'],['photoList','List photo accounts','Ver cuentas de fotos'],['photoNameLabel','New user’s full name','Nombre completo del nuevo usuario'],['photoEmailLabel','New user’s email','Correo del nuevo usuario'],['photoPasswordLabel','Initial password','Contraseña inicial'],['photoCreate','Create photo account','Crear cuenta de fotos']])text(id,en,sp);
 for(const [id,en,sp] of [['taskList','List accounts','Ver cuentas'],['taskNameLabel','New username','Nuevo usuario'],['taskEmailLabel','Email','Correo'],['taskSecretLabel','New or reset password','Contraseña nueva o de restablecimiento'],['taskAdd','Create task account','Crear cuenta de tareas']])text(id,en,sp);
 text('vaultHelp','Invited users create their own master password in Vaultwarden.','Los usuarios invitados crean su contraseña maestra en Vaultwarden.');
 text('vaultList','List vault accounts','Ver cuentas de la bóveda');text('vaultEmailLabel','Invitation email','Correo de invitación');text('vaultSend','Invite','Invitar');
 for(const [id,en,sp] of [['musicAuthLabel','Music owner password for this operation','Contraseña del propietario de música para esta operación'],['musicList','List accounts','Ver cuentas'],['musicNameLabel','Username','Usuario'],['musicEmailLabel','Email','Correo'],['musicPasswordLabel','New or reset password','Contraseña nueva o de restablecimiento'],['musicAdd','Create music account','Crear cuenta de música']])text(id,en,sp);
 $('managementPanel').hidden=!managementPage;
 for(const [id,en,sp] of [['managementView','Management','Administración'],['managementTitle','Server management','Administración del servidor'],['diagnosticsTitle','Diagnostics','Diagnóstico'],['diagnosticsRefresh','Refresh diagnostics','Actualizar diagnóstico'],['diagnosticsDownload','Download support bundle','Descargar diagnóstico de soporte'],['diagnosticsWindowLabel','Event window','Intervalo de eventos'],['diagnosticsFilterLabel','Filter events','Filtrar eventos'],['diagnosticsLiveLabel','Refresh selected events automatically','Actualizar eventos seleccionados automáticamente'],['usersTitle','User management','Usuarios'],['usersHelp','Manage accounts for the supported applications installed on this appliance.','Administra las cuentas de las aplicaciones compatibles instaladas en este equipo.'],['accountAppLabel','Application','Aplicación'],['accountList','List accounts','Ver cuentas'],['accountUserLabel','Username','Usuario'],['accountPasswordLabel','Password','Contraseña'],['accountAdd','Create standard account','Crear cuenta estándar'],['accountAlsoLabel','Also create in the other supported application','Crear también en la otra aplicación compatible'],['accountOtherLabel','Password for the other application','Contraseña para la otra aplicación']])text(id,en,sp);
 for(const id of ['diagnosticsRefresh','diagnosticsDownload','accountList','accountAdd'])$(id).disabled=busy;
}
$('diagnosticsDownload').onclick=()=>action(async()=>{
 const bundle=await managementApi({action:'support-bundle'});
 const url=URL.createObjectURL(new Blob([JSON.stringify(bundle,null,2)],{type:'application/json'}));
 const link=document.createElement('a');link.href=url;link.download='jobbi-support.json';
 link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
});
function managementButton(label,fn){const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=()=>action(fn);return b}
function renderAccountTargets(){
 const app=$('accountApp').value;
 $('standardTitle').textContent=app==='movies'?'StreamHub':'Nextcloud';
 $('standardIcon').textContent=app==='movies'?'▶':'☁';
 $('standardAccounts').classList.toggle('app-movies',app==='movies');
 $('standardAccounts').classList.toggle('app-files',app!=='movies');
 const other=managementCaps.account_apps.length===2;
 $('accountAlso').hidden=!other;
 $('accountOtherField').hidden=!other||!$('accountIncludeOther').checked;
 $('accountOtherPassword').required=!$('accountOtherField').hidden;
}
$('accountIncludeOther').onchange=renderAccountTargets;
async function loadManagement(){
 managementCaps=await managementApi({action:'capabilities'});
 buildBulkAccounts();
 const appNames={music:'Jobbi Music',movies:'StreamHub',photos:'Immich',files:'Nextcloud',passwords:'Vaultwarden',tasks:'Vikunja',dns:'Pi-hole',monitor:'Uptime Kuma',soulseek:'Soulseek',invidious:'Invidious'};
 const groups=(managementCaps.installed_apps||[]).filter(id=>Object.hasOwn(appNames,id));
 $('appPowerGroup').replaceChildren(...groups.map(id=>new Option(appNames[id],id)));$('appPower').hidden=!groups.length;
 $('appPowerState').textContent='';
 $('musicAccounts').hidden=!managementCaps.music_accounts;
 $('vaultAccounts').hidden=!managementCaps.vault_accounts;
 $('taskAccounts').hidden=!managementCaps.task_accounts;
 $('photoAccounts').hidden=!managementCaps.photo_accounts;
 $('accountApp').replaceChildren(...managementCaps.account_apps.map(id=>new Option(id==='movies'?'StreamHub':'Nextcloud',id)));
 renderAccountTargets();
 $('standardAccounts').hidden=!managementCaps.account_apps.length;
 $('accountCreate').hidden=!managementCaps.account_apps.length;$('accountList').hidden=!managementCaps.account_apps.length;
 await refreshDiagnostics();if(managementCaps.account_apps.length)await refreshAccounts();
}
let diagnosticTimeline=[], diagnosticService='';
async function loadDiagnosticTimeline(service){
 const response=await managementApi({action:'timeline',service,minutes:Number($('diagnosticsWindow').value)});
 diagnosticService=service;
 diagnosticTimeline=response.events;
 $('diagnosticsTimelineTitle').textContent=service+' · '+response.events.length+' '+tr('events','eventos');
 renderDiagnosticTimeline();
}
setInterval(()=>{
 if(managementPage&&token&&diagnosticService&&$('diagnosticsLive').checked)action(()=>loadDiagnosticTimeline(diagnosticService));
},15000);
function renderDiagnosticTimeline(){
 const query=$('diagnosticsFilter').value.trim().toLowerCase();
 const labels={error:tr('Error','Error'),warning:tr('Warning','Advertencia'),timeout:tr('Timeout','Tiempo de espera')};
 const rows=diagnosticTimeline.map(event=>event.at+' · '+labels[event.type]);
 $('diagnosticsTimeline').replaceChildren(...rows.filter(line=>line.toLowerCase().includes(query)).map(line=>{
  const item=document.createElement('li');item.textContent=line;return item;
 }));
}
$('diagnosticsFilter').oninput=renderDiagnosticTimeline;
function serviceAppearance(id){
 const exact={
  backend:['▶','app-movies','StreamHub API'],frontend:['▶','app-movies','StreamHub web'],dashboard:['⌂','app-system','Home dashboard'],
  navidrome:['♫','app-music','Navidrome'],'jobbi-music':['♫','app-music','Jobbi Music'],'jobbi-quarantine':['♫','app-music',tr('Music storage','Almacenamiento de música')],
  'immich-server':['📷','app-photos','Immich'],'immich-machine-learning':['✦','app-photos',tr('Immich machine learning','IA de Immich')],
  nextcloud:['☁','app-files','Nextcloud'],vikunja:['✓','app-tasks','Vikunja'],vaultwarden:['🔐','app-vault','Vaultwarden'],
  pihole:['◉','app-system','Pi-hole'],'uptime-kuma':['↗','app-system','Uptime Kuma'],prowlarr:['⌕','app-movies','Prowlarr'],torrserver:['▶','app-movies','TorrServer']
 };
 if(Object.hasOwn(exact,id))return exact[id];
 if(/(?:db|redis|postgres|cache)(?:$|-)/.test(id))return ['▤','app-data',null];
 return ['▣','app-system',null];
}
async function refreshDiagnostics(){
 const d=await managementApi({action:'status'});
 $('diagnosticsSummary').textContent=tr('Data free: ','Datos libres: ')+d.data_free_percent+'% · '+tr('RAM available: ','RAM disponible: ')+(d.ram_gib.MemAvailable??'—')+' GiB · '+(d.alerts||[]).join('; ');
 populateLogSources(d.services);
 const host=$('diagnosticsRows');host.replaceChildren();
 for(const s of d.services){
  const row=document.createElement('div');row.className='diagnostic-service';
  const [glyph,kind,display]=serviceAppearance(s.Service);
  const identity=document.createElement('div');identity.className='service-identity';
  const mark=document.createElement('span');mark.className='app-glyph service-glyph '+kind;mark.setAttribute('aria-hidden','true');mark.textContent=glyph;
  const names=document.createElement('div');names.className='service-names';const label=document.createElement('strong');label.textContent=display||s.Service;
  const technical=document.createElement('small');technical.textContent=display?s.Service:'';names.append(label,technical);
  const info=document.createElement('span');info.className='service-health';
  info.dataset.health=s.State==='running'?(s.Health==='healthy'?'healthy':s.Health==='unhealthy'?'bad':s.Health==='starting'?'pending':'running'):(s.State==='exited'||s.State==='dead'?'bad':'pending');
  info.textContent=s.State+' · '+(s.Health||tr('no health check','sin prueba de salud'));
  identity.append(mark,names,info);row.append(identity);
  const controls=document.createElement('div');controls.className='service-actions';
  controls.append(managementButton(tr('Recent events','Eventos recientes'),()=>loadDiagnosticTimeline(s.Service)));
  const open=document.createElement('button');open.type='button';open.textContent=tr('View logs','Ver registros');open.onclick=()=>{$('logsSource').value=s.Service;resetLogSelection();$('logsTitle').scrollIntoView({block:'start'});refreshLiveLogs()};controls.append(open);
  if(managementCaps.restartable.includes(s.Service))controls.append(managementButton(tr('Restart','Reiniciar'),async()=>{if(!confirm(tr('Restart this service?','¿Reiniciar este servicio?')))return;await managementApi({action:'restart',service:s.Service,consent:true});await refreshDiagnostics()}));
  row.append(controls);host.append(row);
 }
}
async function refreshAccounts(){
 renderAccountTargets();const app=$('accountApp').value;if(!app)return;
 const d=await managementApi({action:'list',app});const host=$('accountRows');host.replaceChildren();
 for(const u of d.users){const row=document.createElement('div');row.className='management-row';const name=document.createElement('strong');name.textContent=u.username;row.append(name);
 if(app==='movies'){const info=document.createElement('span');info.textContent=u.isAdmin?tr('Administrator','Administrador'):u.disabled?tr('Disabled','Deshabilitado'):tr('Enabled','Habilitado');row.append(info);
 if(!u.isAdmin){row.append(managementButton(u.disabled?tr('Enable','Habilitar'):tr('Disable','Deshabilitar'),async()=>{if(!confirm(tr('Change account access?','¿Cambiar acceso de cuenta?')))return;await managementApi({app,action:u.disabled?'enable':'disable',id:u.id,consent:true});await refreshAccounts()}));row.append(managementButton(tr('Reset with password field','Restablecer con campo contraseña'),async()=>{const pw=$('accountPassword').value;$('accountPassword').value='';if(pw.length<12||!confirm(tr('Reset this user password?','¿Restablecer contraseña?')))return;await managementApi({app,action:'reset-password',id:u.id,password:pw,consent:true});await refreshAccounts()}));}}
 if(app==='files')row.append(managementButton(tr('Account controls','Controles de cuenta'),async()=>{
  const info=await managementApi({app,action:'inspect',username:u.username});
  const controls=document.createElement('div');
  if(!info.managed){
   controls.textContent=tr('Manage this account in Nextcloud.','Administra esta cuenta en Nextcloud.');
  }else{
   const change=info.disabled?'enable':'disable';
   const access=info.disabled?tr('Enable','Habilitar'):tr('Disable','Deshabilitar');
   controls.append(managementButton(access,async()=>{
    if(!confirm(tr('Change account access?','¿Cambiar acceso de cuenta?')))return;
    await managementApi({app,action:change,username:u.username,consent:true});await refreshAccounts();
   }));
   controls.append(managementButton(tr('Reset with password field','Restablecer con campo contraseña'),async()=>{
    const password=$('accountPassword').value;$('accountPassword').value='';
    if(password.length<12||!confirm(tr('Reset this user password?','¿Restablecer contraseña?')))return;
    await managementApi({app,action:'reset-password',username:u.username,password,consent:true});await refreshAccounts();
   }));
  }
  row.lastElementChild.replaceWith(controls);
 }));
 host.append(row);}
}
$('diagnosticsRefresh').onclick=()=>action(refreshDiagnostics);$('accountList').onclick=()=>action(refreshAccounts);$('accountApp').onchange=()=>action(refreshAccounts);
$('accountCreate').onsubmit=e=>{
 e.preventDefault();
 const app=$('accountApp').value, username=$('accountUsername').value;
 const passwords={[app]:$('accountPassword').value};
 const other=managementCaps.account_apps.find(id=>id!==app);
 if(other&&$('accountIncludeOther').checked)passwords[other]=$('accountOtherPassword').value;
 $('accountPassword').value='';
 $('accountOtherPassword').value='';
 if(!confirm(tr('Create these standard accounts?','¿Crear estas cuentas estándar?')))return;
 action(async()=>{
  const response=await managementApi({action:'create-accounts',username,passwords,consent:true});
  $('managementNotice').textContent=Object.entries(response.results).map(([id,result])=>
   (id==='movies'?'StreamHub':'Nextcloud')+' · '+(result==='created'?tr('Created','Creada'):tr('Check the account list before retrying','Consulta la lista antes de reintentar'))
  ).join(' / ');
  await refreshAccounts();
 });
};

function photoAccountAction(create){
 const admin_email=$('photoAdmin').value,admin_password=$('photoAuth').value;
 if(!admin_email||!admin_password||busy)return;
 const q={app:'photos',action:create?'create':'list',admin_email,admin_password};
 if(create){
  if(!confirm(tr('Create an ordinary Immich account?','¿Crear una cuenta normal de Immich?')))return;
  Object.assign(q,{name:$('photoName').value,email:$('photoEmail').value,password:$('photoPassword').value,consent:true});
 }
 $('photoAuth').value='';$('photoPassword').value='';$('photoUsers').replaceChildren();
 action(async()=>{
  const result=await managementApi(q);
  if(create){$('photoAccounts').reset();text('managementNotice','Photo account created. A password change is required.','Cuenta de fotos creada. Se requiere cambiar la contraseña.');}
  else for(const user of result.users){const row=document.createElement('li');row.textContent=user.username+' · '+user.email;$('photoUsers').append(row);}
 });
}
$('photoList').onclick=()=>photoAccountAction(false);
$('photoAccounts').onsubmit=e=>{e.preventDefault();photoAccountAction(true)};

var fleetMaintenanceRequest=null;
function fleetLabel(id){return tr(...(fleetOperationLabels[id]||[id,id]));}
function drawStandingChoices(){
 $('fleetRestartTargets').value=fleetStanding.operations.filter(x=>x.startsWith('restart:')).map(x=>x.slice(8)).join(', ');
 $('fleetPackageTarget').value=fleetStanding.operations.find(x=>x.startsWith('package-update:'))?.slice(15)||'';

 const container=$('fleetStandingChoices');
 container.replaceChildren(...standingFleetOperations.map(id=>{
  const label=document.createElement('label');label.className='checkline';
  const check=document.createElement('input');check.type='checkbox';check.value=id;check.checked=fleetStanding.operations.includes(id);
  const caption=document.createElement('span');caption.dataset.operation=id;
  label.append(check,caption);return label;
 }));
}
async function fleetGrant(request){
 fleetStanding=await api({action:'fleet_maintenance',request});
 drawStandingChoices();renderFleetMaintenance();
}

function renderFleetMaintenance(){
 const q=fleetMaintenanceRequest;
 if(!$('fleetStandingChoices').childElementCount)drawStandingChoices();
 text('fleetStandingTitle','Standing maintenance permission','Permiso permanente de mantenimiento');
 text('fleetStandingHelp','Authorize selected operations for 30 days. Backups, restarts and approved package updates may interrupt service.','Autoriza las operaciones seleccionadas por 30 días. Los respaldos, reinicios y actualizaciones aprobadas pueden interrumpir el servicio.');
 text('fleetRestartLabel','Restart services (comma-separated IDs)','Servicios que se pueden reiniciar (identificadores separados por coma)');
 text('fleetPackageLabel','Approved stable release tag','Etiqueta de versión estable aprobada');
 text('fleetStandingSave','Authorize for 30 days','Autorizar por 30 días');
 text('fleetStandingRevoke','Revoke permission','Revocar permiso');
 for(const label of $('fleetStandingChoices').querySelectorAll('[data-operation]'))label.textContent=fleetLabel(label.dataset.operation);
 $('fleetStandingSave').disabled=busy||fleetState!=='enabled';
 $('fleetStandingRevoke').disabled=busy;
 $('fleetStandingState').textContent=fleetStanding.expires?tr('Authorized until ','Autorizado hasta ')+new Date(fleetStanding.expires).toLocaleString(es?'es':'en'):tr('No standing permission','Sin permiso permanente');
 for(const [id,en,sp] of [['fleetMaintenanceTitle','Fleet maintenance requests','Solicitudes de mantenimiento de Fleet'],['fleetMaintenanceHelp','Review each technician request before it runs. Updates and backups can interrupt service.','Revisa cada solicitud antes de ejecutarla. Las actualizaciones y copias pueden interrumpir el servicio.'],['fleetMaintenanceRefresh','Check requests','Consultar solicitudes'],['fleetMaintenanceApprove','Approve exact request','Aprobar solicitud exacta'],['fleetMaintenanceReject','Reject request','Rechazar solicitud']])text(id,en,sp);
 $('fleetMaintenanceRequest').textContent=q?fleetLabel(q.operation)+' · '+q.target+' · '+tr('Expires: ','Vence: ')+q.expires:'';
 $('fleetMaintenanceRefresh').disabled=busy||fleetState!=='enabled';
 $('fleetMaintenanceApprove').disabled=busy||!q||fleetState!=='enabled';
 $('fleetMaintenanceReject').disabled=busy||!q||fleetState!=='enabled';
}
async function fleetMaintenanceCheck(){
 fleetMaintenanceRequest=(await api({action:'fleet_maintenance',request:{action:'list'}})).request;
 text('fleetMaintenanceStatus',fleetMaintenanceRequest?'Awaiting your decision.':'No pending requests.',fleetMaintenanceRequest?'Esperando tu decisión.':'No hay solicitudes pendientes.');
 renderFleetMaintenance();
}
$('fleetMaintenanceRefresh').onclick=()=>action(async()=>{await fleetGrant({action:'grant-status'});await fleetMaintenanceCheck()});
$('fleetStandingSave').onclick=()=>{
 const operations=Array.from($('fleetStandingChoices').querySelectorAll('input:checked'),input=>input.value);
 for(const service of $('fleetRestartTargets').value.split(',').map(x=>x.trim()).filter(Boolean)) operations.push('restart:'+service);
 const release=$('fleetPackageTarget').value.trim();
 if(release)operations.push('package-update:'+release);
 if(operations.length&&confirm(tr('Authorize these Fleet operations for 30 days?','¿Autorizar estas operaciones de Fleet por 30 días?')))
  action(()=>fleetGrant({action:'enable-grant',operations,consent:true}));
};
$('fleetStandingRevoke').onclick=()=>action(()=>fleetGrant({action:'revoke-grant',consent:true}));
for(const [id,verb] of [['fleetMaintenanceApprove','approve'],['fleetMaintenanceReject','reject']])$(id).onclick=()=>{const q=fleetMaintenanceRequest;if(!q||!confirm(tr('Confirm '+verb+' '+q.operation+' '+q.target+'?','¿'+(verb==='approve'?'Aprobar':'Rechazar')+' '+(fleetOperationLabels[q.operation]?.[1]||q.operation)+' '+q.target+'?')))return;action(async()=>{fleetMaintenanceRequest=null;renderFleetMaintenance();const result=await api({action:'fleet_maintenance',request:{action:verb,request:q,consent:true}});$('fleetMaintenanceStatus').textContent=(({approved:tr('Approved','Aprobado'),rejected:tr('Rejected','Rechazado'),completed:tr('Completed','Completado'),failed:tr('Failed','Falló')})[result.state]||result.state)+(result.reported===false?' · '+tr('Fleet report unavailable','Informe a Fleet no disponible'):'');})};

function renderSshProvision(){
 for(const [id,en,sp] of [['sshProvisionTitle','Configure remote support','Configurar soporte remoto'],['sshProvisionHelp','Advanced manual setup only. Prefer Guided setup from Fleet above.','Configuración manual avanzada. Se recomienda la configuración guiada de Fleet.'],['sshPrepare','Generate public request','Generar solicitud pública'],['sshAssignmentLabel','Verified public assignment from technician','Asignación pública verificada del técnico'],['sshApply','Apply verified assignment','Aplicar asignación verificada']])text(id,en,sp);
 const allowed=fleetState==='enabled'&&sshSupportState?.state==='not_configured';
 $('sshProvision').hidden=!allowed&&sshSupportState?.state!=='ready';
 $('sshPrepare').disabled=busy||!allowed;$('sshApply').disabled=busy||!allowed;
}
$('sshPrepare').onclick=()=>action(async()=>{if(!confirm(tr('Generate a dedicated SSH identity for support?','¿Generar una identidad SSH dedicada para soporte?')))return;const d=await api({action:'ssh_support',request:{action:'prepare',consent:true}});$('sshPublic').value=JSON.stringify(d,null,2)});
$('sshApply').onclick=()=>action(async()=>{const assignment=JSON.parse($('sshAssignment').value);if(!confirm(tr('I verified this relay assignment and technician key through a trusted channel.','Verifiqué esta asignación y la clave del técnico por un canal de confianza.')))return;sshSupportState=await api({action:'ssh_support',request:{action:'apply',assignment,consent:true}});$('sshAssignment').value='';$('sshPublic').value='';renderSshSupport()});

async function taskRequest(request){
 const result=await managementApi({...request,app:'tasks'});
 if(request.action!=='list'){
  text('managementNotice','Vikunja accepted the request.','Vikunja aceptó la solicitud.');
  return taskRequest({action:'list'});
 }
 const rows=$('taskRows');rows.replaceChildren();
 for(const user of result.users){
  const row=document.createElement('div');row.className='management-row';
  const label=document.createElement('strong');label.textContent=user.username+' · '+user.email+' · '+user.status;row.append(label);
  if(user.managed)for(const [cmd,title] of [['enable',tr('Enable','Habilitar')],['disable',tr('Disable','Deshabilitar')],['reset-password',tr('Reset with password field','Restablecer con campo contraseña')],['request-removal',tr('Request removal by email','Solicitar eliminación por correo')]]){
   row.append(managementButton(title,async()=>{
    if(!confirm(title+' · '+user.username+'?'))return;
    const q={action:cmd,id:user.id,username:user.username,consent:true};
    if(cmd==='reset-password'){q.password=$('taskSecret').value;$('taskSecret').value='';}
    await taskRequest(q);
   }));
  }
  rows.append(row);
 }
}
$('taskList').onclick=()=>action(()=>taskRequest({action:'list'}));
$('taskCreate').onsubmit=e=>{
 e.preventDefault();if(!confirm(tr('Create a local Vikunja account?','¿Crear una cuenta local de Vikunja?')))return;
 const request={action:'create',username:$('taskName').value,email:$('taskEmail').value,password:$('taskSecret').value,consent:true};
 $('taskSecret').value='';action(()=>taskRequest(request));
};

async function listVaultUsers(){
 const result=await managementApi({app:'passwords',action:'list'});const rows=$('vaultRows');rows.replaceChildren();
 for(const user of result.users){const row=document.createElement('div');row.className='management-row';
  const name=document.createElement('strong');name.textContent=user.email;row.append(name);
  const label=user.enabled?tr('Disable','Deshabilitar'):tr('Enable','Habilitar');
  row.append(managementButton(label,async()=>{
   if(!confirm(label+' · '+user.email+'?'))return;
   await managementApi({app:'passwords',action:user.enabled?'disable':'enable',id:user.id,email:user.email,consent:true});await listVaultUsers();
  }));rows.append(row);
 }
}
$('vaultList').onclick=()=>action(listVaultUsers);
$('vaultInvite').onsubmit=e=>{e.preventDefault();const email=$('vaultEmail').value;
 if(!confirm(tr('Invite ','¿Invitar a ')+email+'?'))return;
 action(async()=>{await managementApi({app:'passwords',action:'invite',email,consent:true});$('vaultInvite').reset();await listVaultUsers();});
};

async function musicRequest(request){
 if(!$('musicAuth').reportValidity())return;
 const admin_password=$('musicAuth').value;$('musicAuth').value='';
 const response=await managementApi({...request,app:'music',admin_password});
 const rows=$('musicRows');rows.replaceChildren();
 if(request.action!=='list'){text('managementNotice','Music account updated.','Cuenta de música actualizada.');return;}
 for(const user of response.users){
  const row=document.createElement('div');row.className='management-row';const name=document.createElement('strong');name.textContent=user.username;row.append(name);
  if(user.managed){
   row.append(managementButton(tr('Reset with password field','Restablecer con campo contraseña'),async()=>{
    if(!confirm(tr('Reset password for ','¿Restablecer la contraseña de ')+user.username+'?'))return;
    const password=$('musicSecret').value;$('musicSecret').value='';
    await musicRequest({action:'reset-password',username:user.username,id:user.id,password,consent:true});
   }));
   row.append(managementButton(tr('Remove account','Eliminar cuenta'),async()=>{
    if(prompt(tr('Removal can delete personal playlists. Type the username to confirm: ','La eliminación puede borrar listas personales. Escribe el usuario para confirmar: ')+user.username)!==user.username)return;
    await musicRequest({action:'remove',username:user.username,id:user.id,consent:true});
   }));
  }
  rows.append(row);
 }
}
$('musicList').onclick=()=>action(()=>musicRequest({action:'list'}));
$('musicCreate').onsubmit=e=>{e.preventDefault();
 if(!$('musicAuth').reportValidity()||!confirm(tr('Create a standard music account?','¿Crear una cuenta normal de música?')))return;
 const request={action:'create',username:$('musicName').value,email:$('musicEmail').value,password:$('musicSecret').value,consent:true};
 $('musicSecret').value='';action(()=>musicRequest(request));
};

function renderLogsLabels(){
 for(const [id,en,sp] of [['logsTitle','Live logs','Registros en vivo'],['logsHelp','Private owner-only view. Recent retained log messages, with best-effort secret redaction. Logs may still contain personal information. No automatic upload or export. Host logs depend on existing journal permissions.','Vista privada del propietario. Mensajes recientes disponibles, con ocultación de secretos cuando se detectan. Pueden contener información personal. Sin carga ni exportación automática. Los registros del sistema dependen de permisos existentes.'],['logsSourceLabel','Service or host unit','Servicio o unidad del sistema'],['logsWindowLabel','Time window','Intervalo'],['logsLimitLabel','Recent lines','Líneas recientes'],['logsLevelLabel','Severity','Gravedad'],['logsSearchLabel','Search messages','Buscar mensajes'],['logsRefresh','Refresh logs','Actualizar registros'],['logsLiveLabel','Live refresh (3 seconds)','Actualización en vivo (3 segundos)'],['logsFollowLabel','Follow newest','Seguir los más recientes']])text(id,en,sp);
 const labels={all:tr('All','Todos'),error:'Error',warning:tr('Warning','Advertencia'),info:'Info',debug:tr('Debug','Depuración'),other:tr('Other','Otros')};
 for(const opt of $('logsLevel').options)opt.textContent=labels[opt.value];
 renderLogRows();
}
function clearLiveLogs(){
 logGeneration++;logRows=[];logResult=null;$('logsLive').checked=false;$('logsSearch').value='';$('logsStatus').textContent='';$('logsCount').textContent='';$('logsRows').replaceChildren();$('logsSource').replaceChildren();
}
function populateLogSources(services){
 const select=$('logsSource'),old=select.value;
 const names=[...new Set(services.map(s=>s.Service).filter(s=>typeof s==='string'))].sort();
 select.replaceChildren(...names.map(name=>new Option(name,name)),...Object.entries({'host-docker':'Docker host','host-owner':'JobbiSoft owner console','host-setup':'JobbiSoft setup','host-tailscale':'Tailscale host'}).map(([id,label])=>new Option(label,id)));
 if([...select.options].some(o=>o.value===old))select.value=old;
 else {resetLogSelection();}
}
function resetLogSelection(){logGeneration++;logRows=[];logResult=null;$('logsStatus').textContent='';renderLogRows()}
function renderLogRows(){
 const host=$('logsRows'),query=$('logsSearch').value.trim().toLowerCase(),level=$('logsLevel').value,viewport=$('logsViewport'),scroll=viewport.scrollTop;
 const filtered=logRows.filter(row=>(level==='all'||row.level===level)&&(!query||(row.at+' '+row.level+' '+row.message).toLowerCase().includes(query)));
 host.replaceChildren(...filtered.map(row=>{const li=document.createElement('li'),meta=document.createElement('span'),msg=document.createElement('span');meta.className='log-meta';meta.textContent=row.at+' · '+row.level;msg.className='log-message';msg.textContent=row.message;li.dataset.level=row.level;li.append(meta,msg);return li}));
 if(logResult)$('logsCount').textContent=filtered.length+' / '+logRows.length+' '+tr('messages in retained sample','mensajes en muestra disponible')+(logResult.truncated?' · '+tr('Byte limit reached; older output omitted','Límite alcanzado; salida anterior omitida'):'')+(logRows.length>=logResult.limit?' · '+tr('Line limit reached','Límite de líneas alcanzado'):'');
 else $('logsCount').textContent='';
 viewport.scrollTop=$('logsFollow').checked?viewport.scrollHeight:scroll;
}
async function refreshLiveLogs(){
 if(!managementPage||!token||!$('logsSource').value||logLoading||busy||document.hidden)return;
 const generation=logGeneration,session=token;
 logLoading=true;
 try{
  const result=await managementApi({action:'logs',service:$('logsSource').value,minutes:Number($('logsWindow').value),limit:Number($('logsLimit').value)});
  if(generation!==logGeneration||session!==token)return;
  logRows=result.entries;logResult=result;renderLogRows();
  $('logsStatus').textContent=tr('Last refreshed: ','Última actualización: ')+new Date(result.at).toLocaleTimeString();
 }catch{
  if(generation===logGeneration&&session===token)$('logsStatus').textContent=tr('Logs unavailable or maintenance busy. Showing last successful sample, if any.','Registros no disponibles o mantenimiento ocupado. Se muestra la última muestra disponible.');
 }finally{logLoading=false;if(generation!==logGeneration&&session===token&&$('logsLive').checked)refreshLiveLogs()}
}
for(const id of ['logsSource','logsWindow','logsLimit'])$(id).onchange=()=>{resetLogSelection();refreshLiveLogs()};
$('logsSearch').oninput=renderLogRows;$('logsLevel').onchange=renderLogRows;$('logsFollow').onchange=renderLogRows;
$('logsRefresh').onclick=refreshLiveLogs;$('logsLive').onchange=()=>{if($('logsLive').checked)refreshLiveLogs()};
setInterval(()=>{if(managementPage&&$('logsLive').checked)refreshLiveLogs()},3000);

const roleApps=new Set(['movies','files','music','photos']);
function buildBulkAccounts(){
 const available={movies:'StreamHub',files:'Nextcloud',music:'Jobbi Music',photos:'Immich',tasks:'Vikunja',passwords:'Vaultwarden'},installed=new Set(managementCaps.account_apps);
 for(const [id,flag] of Object.entries({music:'music_accounts',photos:'photo_accounts',tasks:'task_accounts',passwords:'vault_accounts'}))if(managementCaps[flag])installed.add(id);
 const host=$('multiTargets');host.replaceChildren();
 for(const [id,title] of Object.entries(available)){
  if(!installed.has(id))continue;
  const row=document.createElement('div');row.dataset.app=id;
  const label=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.onchange=renderBulkAccounts;label.append(check,title);row.append(label);
  const role=document.createElement('select');role.className='form-control';role.setAttribute('aria-label',title+' role');role.hidden=true;
  for(const value of ['user','admin']){if(value==='admin'&&!roleApps.has(id))continue;const opt=document.createElement('option');opt.value=value;opt.textContent=value==='admin'?'Admin':'User';role.append(opt)}row.append(role);host.append(row)
 }
 $('multiAccounts').hidden=!host.children.length;renderBulkAccounts()
}
$('multiSelectAll').onchange=()=>{for(const row of $('multiTargets').children)row.querySelector('[type=checkbox]').checked=$('multiSelectAll').checked;renderBulkAccounts()};
$('multiPerServiceRole').onchange=renderBulkAccounts;
$('multiRole').onchange=()=>{for(const row of $('multiTargets').children){const role=row.querySelector('select');role.value=roleApps.has(row.dataset.app)?$('multiRole').value:'user'}renderBulkAccounts()};
function renderBulkAccounts(){
 text('multiSelectAllLabel','Select all services','Seleccionar todos los servicios');text('multiSharedPasswordLabel','Initial password','Contraseña inicial');
 text('multiTitle','Provision accounts together','Crear cuentas en varias aplicaciones');text('multiUsernameLabel','Username','Usuario');text('multiEmailLabel','User email','Correo del usuario');
 text('multiRoleLabel','Role for selected services','Rol para los servicios seleccionados');text('multiPerRoleLabel','Choose roles by service','Elegir roles por servicio');
 text('multiRoleHelp','Vikunja and Vaultwarden support ordinary accounts only here. Vaultwarden sends an invitation; the user sets the vault password.','Vikunja y Vaultwarden solo admiten cuentas normales aquí. Vaultwarden envía una invitación; el usuario crea su contraseña.');
 text('multiNativeAuthTitle','Existing administrator authorization','Autorización del administrador existente');text('multiNativeAuthHelp','Required by Navidrome and Immich; these are not the new user’s password.','Requerida por Navidrome e Immich; no es la contraseña del nuevo usuario.');
 text('multiMusicLabel','Music administrator password','Contraseña del administrador de música');text('multiAdminLabel','Immich administrator email','Correo del administrador de Immich');text('multiAuthLabel','Immich administrator password','Contraseña del administrador de Immich');text('multiSubmit','Provision selected accounts','Crear las cuentas seleccionadas');
 const chosen=[];
 for(const row of $('multiTargets').children){const check=row.querySelector('[type=checkbox]'),role=row.querySelector('select');if(check.checked)chosen.push(row.dataset.app);check.disabled=busy;role.hidden=!check.checked||!$('multiPerServiceRole').checked;role.disabled=busy||!roleApps.has(row.dataset.app);for(const opt of role.options)opt.textContent=opt.value==='admin'?tr('Admin','Administrador'):tr('User','Usuario')}
 for(const opt of $('multiRole').options)opt.textContent=opt.value==='admin'?tr('Admin','Administrador'):tr('User','Usuario');
 for(const [field,needed] of Object.entries({multiUsername:chosen.some(x=>x!=='passwords'),multiEmail:!!chosen.length,multiMusic:chosen.includes('music'),multiAdmin:chosen.includes('photos'),multiAuth:chosen.includes('photos')})){const input=$(field);input.parentElement.hidden=!needed;input.disabled=!needed||busy;input.required=needed}
 $('multiNativeAuth').hidden=!chosen.some(x=>x==='music'||x==='photos');
 if(!$('multiNativeAuth').hidden&&[...$('multiNativeAuth').querySelectorAll('input')].some(x=>x.required&&!x.value))$('multiNativeAuth').open=true;
 const count=$('multiTargets').children.length,all=$('multiSelectAll'),shared=$('multiSharedPassword');
 all.checked=count>0&&chosen.length===count;all.indeterminate=chosen.length>0&&chosen.length<count;all.disabled=busy||!count;
 shared.disabled=busy||!chosen.some(id=>id!=='passwords');shared.parentElement.hidden=!chosen.some(id=>id!=='passwords');shared.required=!shared.parentElement.hidden;
 $('multiRole').disabled=busy||!chosen.length;$('multiPerServiceRole').disabled=busy||!chosen.length;$('multiSubmit').disabled=!chosen.length||busy;
}
$('multiAccounts').onsubmit=e=>{
 e.preventDefault();if(busy)return;
 const form=$('multiAccounts'),username=$('multiUsername').value,email=$('multiEmail').value,password=$('multiSharedPassword').value;
 const targets=[...$('multiTargets').children].filter(row=>row.querySelector('input').checked);
 const jobs=targets.map(row=>{
  const app=row.dataset.app,q={app,action:app==='passwords'?'invite':'create',consent:true};
  if(app!=='passwords')q.password=password;
  if(roleApps.has(app)){const role=$('multiPerServiceRole').checked?row.querySelector('select').value:$('multiRole').value;q.role=role}
  if(['music','files','movies','tasks'].includes(app))q.username=username;
  if(['music','tasks','photos','passwords'].includes(app))q.email=email;
  if(app==='music')q.admin_password=$('multiMusic').value;
  if(app==='photos')Object.assign(q,{name:username,admin_email:$('multiAdmin').value,admin_password:$('multiAuth').value});
  return q
 });
 if(!jobs.length||!confirm(tr('Create the selected accounts with the displayed roles and send any vault invitation?','¿Crear las cuentas seleccionadas con los roles indicados y enviar la invitación a la bóveda?')))return;
 const session=token;form.querySelectorAll('[type=password]').forEach(input=>input.value='');
 const results=$('multiResults');results.replaceChildren();
 action(async()=>{
  for(const [index,q] of jobs.entries()){
   if(!token||token!==session)return;
   let success=false;try{success=(await managementApi(q)).ok===true}catch{}
   if(!token||token!==session)return;
   const row=targets[index],check=row.querySelector('[type=checkbox]'),li=document.createElement('li');if(success)check.checked=false;
   li.textContent=check.parentElement.textContent+' · '+(success?(q.action==='invite'?tr('Invited','Invitación enviada'):tr('Created','Creada')):tr('Check the account list before retrying','Consulta la lista antes de reintentar'));results.append(li)
  }
 })
};

function changeAppPower(start){
 const selector=$('appPowerGroup'),group=selector.value,label=selector.selectedOptions[0]?.textContent;
 if(!group||!confirm((start?tr('Start ','¿Iniciar '):tr('Stop ','¿Detener '))+label+'?'))return;
 action(async()=>{
  $('appPowerState').textContent='';
  const state=await managementApi({action:start?'start-application':'stop-application',group,consent:true});
  if(state.running!==start)throw Error('state');
  $('appPowerState').textContent=label+' · '+(start?tr('Containers running','Contenedores en ejecución'):tr('Containers stopped','Contenedores detenidos'));
  await refreshDiagnostics();
 });
}
$('appStart').onclick=()=>changeAppPower(true);
$('appStop').onclick=()=>changeAppPower(false);

$('replacementForm').onsubmit=e=>{
 e.preventDefault();if(!confirm(tr('Restore this backup to a separate stopped project on the replacement appliance?','¿Restaurar este respaldo en un proyecto separado y detenido en el equipo de reemplazo?')))return;
 action(async()=>{
  const result=await recoveryApi({operation:'stage-replacement',backup:$('replacementName').value,manifest:$('replacementHash').value,consent:true});
  text('recoveryStatus','Restored and stopped: '+result.candidate,'Restaurada y detenida: '+result.candidate);
 });
};


var serviceCatalog=null;
function renderServiceLifecycle(){
 for(const [id,en,sp] of [
 ['serviceLifecycleTitle','Service catalog','Catálogo de servicios'],
 ['serviceLifecycleHelp','Install frozen native services, set up new owner accounts, or retire a service without deleting its data. Existing private routes and restored releases require review.','Instala servicios nativos fijados, configura cuentas de propietario o retira un servicio sin eliminar sus datos. Las rutas privadas y versiones restauradas requieren revisión.'],
 ['serviceCatalogRefresh','Refresh service catalog','Actualizar catálogo'],['serviceGroupLabel','Application','Aplicación'],
 ['serviceDnsLabel','New Pi-hole admin password','Nueva contraseña de Pi-hole'],
 ['serviceInstall','Install','Instalar'],['serviceResume','Resume installation','Reanudar instalación'],
 ['servicePause','Stop interrupted installation','Detener instalación interrumpida'],
 ['serviceTest','Test connection','Probar conexión'],['serviceValidate','Validate configuration','Validar configuración'],['serviceDnsRotateLabel','New Pi-hole password','Nueva contraseña de Pi-hole'],['serviceDnsRotateButton','Verify and apply password','Verificar y aplicar contraseña'],
 ['serviceUninstall','Uninstall (keep data)','Desinstalar (conservar datos)'],['serviceReinstall','Reinstall retained application','Reinstalar aplicación conservada'],
 ['serviceRetire','Retire (keep data)','Retirar (conservar datos)'],['serviceRestore','Restore to launcher','Restaurar al inicio'],
 ['serviceRouteRecover','Recover interrupted private route','Recuperar ruta privada interrumpida'],
 ['serviceConfigRecover','Recover interrupted configuration','Recuperar configuración interrumpida'],
 ['serviceInspectSettings','Read application configuration','Consultar configuración de la aplicación'],
 ['serviceDnssecLabel','DNSSEC validation','Validación DNSSEC'],['serviceDnssecSelect','Select after reading configuration','Selecciona después de consultar'],
 ['serviceDnssecOn','Enabled','Activado'],['serviceDnssecOff','Disabled','Desactivado'],
 ['serviceDnsPrivacyLabel','DNS statistics privacy','Privacidad de estadísticas DNS'],['serviceDnsPrivacySelect','Select after reading configuration','Selecciona después de consultar'],
 ['servicePrivacy0','Full statistics','Estadísticas completas'],['servicePrivacy1','Hide domains','Ocultar dominios'],['servicePrivacy2','Hide domains and clients','Ocultar dominios y clientes'],['servicePrivacy3','Anonymize all; no query history','Anonimizar; sin historial de consultas'],
 ['serviceDnsPreferencesRead','Read current DNS settings','Consultar configuración DNS actual'],['serviceDnsPreferencesApply','Apply DNS preferences','Aplicar preferencias DNS'],
 ['serviceNextcloudLanguageLabel','Default language','Idioma predeterminado'],
 ['serviceNextcloudRegionLabel','Default phone region','Región telefónica predeterminada'],
 ['serviceNextcloudApply','Apply Nextcloud defaults','Aplicar valores de Nextcloud'],
 ['serviceNextcloudLocaleLabel','Default locale','Configuración regional predeterminada'],
 ['serviceNextcloudRead','Read current defaults','Consultar valores actuales'],
 ['serviceNextcloudKeepLanguage','Keep current','Conservar actual'],
 ['serviceNextcloudKeepRegion','Keep current','Conservar actual'],
 ['serviceNextcloudKeepLocale','Keep current','Conservar actual'],
 ['serviceOwnerLabel','Owner username','Usuario propietario'],['serviceEmailLabel','Owner email','Correo del propietario'],
 ['serviceSoulseekLegend','Soulseek network account','Cuenta de red Soulseek'],['serviceSoulseekHelp','Credentials are stored only in this appliance’s private provider configuration.','Las credenciales solo se guardan en la configuración privada del proveedor de este equipo.'],
 ['serviceSoulseekApply','Verify and apply network account','Verificar y aplicar cuenta de red'],['serviceSoulseekUsernameLabel','Soulseek network username','Usuario de red Soulseek'],['serviceSoulseekPasswordLabel','Soulseek network password','Contraseña de red Soulseek'],
 ['servicePasswordLabel','Owner password','Contraseña del propietario'],['serviceConfigureButton','Configure owner account','Configurar cuenta de propietario']])text(id,en,sp);
 const row=serviceCatalog?.services.find(s=>s.id===$('serviceGroup').value);
 const blocked=!!serviceCatalog?.blocked, routePending=!!serviceCatalog?.route_pending, configPending=!!serviceCatalog?.config_pending, existingBlocked=routePending||configPending||!!serviceCatalog?.provider_pending||(row?.provider?!(row.provider_existing_allowed??row.provider_allowed):blocked&&!serviceCatalog?.existing_allowed), pending=serviceCatalog?.pending, providerPending=serviceCatalog?.provider_pending;
 $('serviceCatalogRefresh').disabled=busy;
 $('serviceRouteRecover').hidden=!routePending;
 $('serviceRouteRecover').disabled=busy||configPending;
 $('serviceConfigRecover').hidden=!configPending;
 $('serviceConfigRecover').disabled=busy||routePending;
 $('serviceNextcloudSettings').hidden=busy||existingBlocked||row?.id!=='files'||!row.installed||row.disabled||row.uninstalled||!!pending;

 $('serviceInstall').disabled=busy||routePending||configPending||(row?.provider?!row.provider_allowed:blocked&&!row?.routed_install_allowed)||!row||row.installed||!!pending||!!providerPending;
 $('serviceResume').disabled=busy||routePending||configPending||!row||(row.provider?!row.provider_pending:(!!providerPending||(blocked&&!row.routed_install_allowed)||pending!==row.id));
 $('servicePause').disabled=busy||routePending||configPending||!row||(row.provider?!row.provider_pending:(!!providerPending||(blocked&&!row.routed_install_allowed)||pending!==row.id));
 $('serviceRetire').disabled=busy||existingBlocked||!row?.installed||!row.listed||!!pending;
 $('serviceUninstall').disabled=busy||existingBlocked||!row?.installed||!row.disabled||row.listed||!!pending;
 $('serviceReinstall').disabled=busy||existingBlocked||!row?.uninstalled||!!pending;
 $('serviceRestore').disabled=busy||existingBlocked||!row?.installed||(row.listed&&!row.disabled)||row.uninstalled||!!pending;
 $('serviceTest').disabled=busy||existingBlocked||!row?.installed||row.disabled||!!pending;
 $('serviceValidate').disabled=busy||existingBlocked||!row?.installed||row.uninstalled||!!pending;
 const appPreference=appPreferences[row?.id];
 $('serviceAppPreference').hidden=busy||existingBlocked||!appPreference||row?.preference_supported===false||!row?.installed||row.disabled||row.uninstalled||!!pending;
 if(appPreference){
  $('serviceAppPreferenceLabel').textContent=tr(...appPreference.label);
  $('serviceAppPreferenceRead').textContent=tr('Read current preference','Consultar preferencia actual');
  $('serviceAppPreferenceApply').textContent=tr('Apply preference (restarts application)','Aplicar preferencia (reinicia la aplicación)');
  const pref=$('serviceAppPreferenceValue'),old=pref.value;
  pref.replaceChildren(new Option(tr('Read current preference first','Consulta primero la preferencia actual'),''),...appPreference.options.map(([v,en,es])=>new Option(tr(en,es),v)));
  pref.value=appPreference.options.some(([v])=>v===old)?old:'';
 }
 $('serviceSettingsPanel').hidden=busy||existingBlocked||!row?.installed||row.uninstalled||!!pending;
 $('serviceDnsPreferences').hidden=busy||existingBlocked||row?.id!=='dns'||!row.installed||row.disabled||row.uninstalled||!!pending;
 $('serviceDnsSettings').hidden=busy||routePending||configPending||existingBlocked||row?.id!=='dns'||!row.installed||row.disabled||!!pending;
 $('serviceDnsRow').hidden=!row?.dns_password_needed;
 const soulseekEditable=row?.id==='soulseek'&&row.provider_allowed&&!row.disabled&&!row.uninstalled&&!row.provider_pending&&!existingBlocked&&!pending;
 $('serviceSoulseekRow').hidden=!soulseekEditable;
 $('serviceSoulseekApply').hidden=!soulseekEditable||!row.installed;
 $('serviceSoulseekApply').disabled=busy;
 $('serviceSoulseekUsername').required=!$('serviceSoulseekRow').hidden;
 $('serviceSoulseekPassword').required=!$('serviceSoulseekRow').hidden;
 const stagedOwner=pending===row?.id&&serviceCatalog?.phase==='onboarding'&&row.routed_install_allowed;
 $('serviceConfigure').hidden=existingBlocked||(!!pending&&!stagedOwner)||!row?.installed||(!row.listed&&!stagedOwner)||row.disabled||!row.configurable||row.account!=='pending';
 $('serviceOwnerRow').hidden=row?.id==='passwords';$('servicePasswordRow').hidden=row?.id==='passwords';
 $('serviceConfigureButton').disabled=busy;
 if(!busy)showServiceProgress(pending||providerPending?serviceCatalog?.phase:null);
 $('serviceCatalogState').textContent=configPending?tr('Recover the interrupted application configuration before other changes.','Recupera la configuración interrumpida antes de hacer otros cambios.'):routePending?tr('An interrupted private route must be recovered before other service changes.','Debes recuperar la ruta privada interrumpida antes de cambiar otros servicios.'):row?.provider&&row.provider_pending?tr('Provider setup needs review.','La configuración del proveedor requiere revisión.'):existingBlocked?tr('Network or release transition requires technician review. Existing start/stop remains available.','La transición de red o versión requiere revisión técnica. Iniciar y detener sigue disponible.'):pending?(serviceCatalog?.phase==='onboarding'?tr('Complete local owner setup before private HTTPS publication.','Completa la cuenta local antes de publicar HTTPS privado.'):tr('Interrupted installation: ','Instalación interrumpida: ')+pending):row?(row.installed?(row.uninstalled?tr('Uninstalled; data retained','Desinstalado; datos conservados'):row.disabled?tr('Disabled; data retained','Deshabilitado; datos conservados'):row.listed?tr('Installed','Instalado'):tr('Retired; data retained','Retirado; datos conservados')):tr('Available to install','Disponible para instalar')):tr('Refresh to see services.','Actualiza para ver servicios.');
}
async function refreshServiceCatalog(){
 const old=$('serviceGroup').value;
 serviceCatalog=await managementApi({action:'service-catalog'});
 const names={music:'Jobbi Music',movies:'StreamHub',photos:'Immich',files:'Nextcloud',passwords:'Vaultwarden',tasks:'Vikunja',dns:'Pi-hole',monitor:'Uptime Kuma',soulseek:'Soulseek',invidious:'Invidious'};
 $('serviceGroup').replaceChildren(...serviceCatalog.services.map(r=>new Option(names[r.id],r.id)));
 if(serviceCatalog.pending||serviceCatalog.provider_pending)$('serviceGroup').value=serviceCatalog.pending||serviceCatalog.provider_pending;
 else if(serviceCatalog.services.some(r=>r.id===old))$('serviceGroup').value=old;
 renderServiceLifecycle();
}
$('serviceGroup').onchange=()=>{$('serviceNextcloudSettings').reset();$('serviceNextcloudCurrent').textContent='';clearServiceSettings();$('serviceDns').value='';$('serviceSoulseekUsername').value='';$('serviceSoulseekPassword').value='';$('serviceConfigure').reset();$('serviceDnsSettings').reset();renderServiceLifecycle()};
$('serviceCatalogRefresh').onclick=()=>action(refreshServiceCatalog);
$('serviceRouteRecover').onclick=()=>{
 if(!confirm(tr('Restore the previously approved private route and application state? This will not create a new public route.','¿Restaurar la ruta privada y el estado de aplicación aprobados anteriormente? No se creará una ruta pública.')))return;
 action(async()=>{
  try{
   const result=await managementApi({action:'recover-service-route',consent:true});
   $('serviceLifecycleResult').textContent=result.state==='recovered'
    ?tr('Private route and application state recovered.','Se recuperaron la ruta privada y el estado de la aplicación.')
    :tr('Private route recovery needs review.','La recuperación de la ruta privada requiere revisión.');
   await refreshServiceCatalog();
  }catch(e){$('serviceLifecycleResult').textContent=tr('Private route recovery failed; pending state is retained for review.','Falló la recuperación de la ruta privada; el estado pendiente se conserva para revisión.');throw e}
 });
};
function showServiceProgress(phase){
 const labels={onboarding:tr('Owner setup required; no private route published.','Se requiere configurar el propietario; no se publicó una ruta privada.'),review:tr('Provider setup interrupted; review or resume the validated configuration.','Configuración del proveedor interrumpida; revisa o reanuda la configuración validada.'),prepared:tr('Plan saved; preparing images and containers.','Plan guardado; preparando imágenes y contenedores.'),created:tr('Containers created; initializing storage.','Contenedores creados; inicializando almacenamiento.'),initialized:tr('Storage ready; starting services.','Almacenamiento listo; iniciando servicios.'),started:tr('Services started; verifying health and launcher.','Servicios iniciados; verificando estado y acceso.')};
 $('serviceProgress').textContent=labels[phase]||'';
}
function lifecycleOperation(operation,extras={}){
 const group=$('serviceGroup').value;
 if(!group)return;
 const provider=group==='soulseek'||group==='invidious';
 if(['install-service','configure-soulseek'].includes(operation)&&group==='soulseek'&&
    (!$('serviceSoulseekUsername').reportValidity()||!$('serviceSoulseekPassword').reportValidity()))return;
 const prompt=provider&&operation==='install-service'?tr('Install the isolated provider? This can interrupt Jobbi Music. For Soulseek use only authorized files and approve its independent network account. No public route will be created.','¿Instalar el proveedor aislado? Puede interrumpir Jobbi Music. Para Soulseek usa solo archivos autorizados y aprueba su cuenta de red independiente. No se creará una ruta pública.'):tr('Apply this service operation? Data is retained.','¿Aplicar esta operación? Los datos se conservan.');
 if(!confirm(prompt))return;
 if(group==='soulseek'){$('serviceSoulseekUsername').value='';$('serviceSoulseekPassword').value=''}
 action(async()=>{
  $('serviceLifecycleResult').textContent=tr('Operation in progress. Do not retry.','Operación en curso. No reintentes.');
  let poll=null, finished=false;
  const operationToken=token;
  const checkProgress=async()=>{
   try{const p=await managementApi({action:'service-progress'});
    if(!finished&&token===operationToken&&p.group===group)showServiceProgress(p.phase);
   }catch{}
  };
  if(['install-service','resume-service-install','pause-service-install'].includes(operation))poll=setInterval(checkProgress,1500);
  try{
   const result=await managementApi({action:operation,group,consent:true,...extras});
   const states={'awaiting-owner':tr('Installed locally; complete owner setup to publish private HTTPS.','Instalado localmente; configura el propietario para publicar HTTPS privado.'),reachable:tr('Application is reachable.','La aplicación responde.'),'login-required':tr('Application responds; login required.','La aplicación responde; inicia sesión.'),unreachable:tr('Connection test failed.','Falló la prueba de conexión.'),'settings-saved':tr('Settings applied and verified.','Configuración aplicada y verificada.'),validated:tr('Configuration validated: settings, local bindings, and service state match this application.','Configuración validada: los ajustes, enlaces locales y el estado coinciden con esta aplicación.'),'needs-review':tr('Configuration needs review: ','La configuración requiere revisión: '),uninstalled:tr('Uninstalled; application data and images retained.','Desinstalado; datos e imágenes conservados.'),reinstalled:tr('Reinstalled; enable to start.','Reinstalado; habilita para iniciar.'),paused:tr('Stopped; data retained. Resume installation to finish recovery.','Detenido; datos conservados. Reanuda la instalación para completar la recuperación.'),installed:result.account_setup_required?tr('Installed; finish account setup.','Instalado; termina la configuración de cuenta.'):(['soulseek','invidious'].includes(result.group)?tr('Provider installed; test connection.','Proveedor instalado; prueba la conexión.'):tr('Installed; application is ready.','Instalado; la aplicación está lista.')),retired:tr('Retired; containers and data retained.','Retirado; contenedores y datos conservados.'),restored:tr('Restored to launcher.','Restaurado al inicio.'),configured:tr('Owner login verified.','Inicio de sesión del propietario verificado.'),invited:tr('Invitation sent; complete native vault setup.','Invitación enviada; completa la configuración de la bóveda.')};
   const issueLabels={'non-loopback-instance':tr('instance binding is not loopback','el enlace del servidor no es local'),'missing-service-definition':tr('a required service definition is missing','falta una definición de servicio'),'missing-container':tr('a required container is missing','falta un contenedor requerido'),'non-loopback-port':tr('a service port is not loopback-only','un puerto de servicio no está limitado a la interfaz local'),'security-setting':tr('a required security setting differs','un ajuste de seguridad no coincide'),'provider-credentials':tr('provider credentials are incomplete','faltan credenciales del proveedor'),'https-setting':tr('the HTTPS setting differs','el ajuste HTTPS no coincide'),'origin-setting':tr('the canonical application URL differs','la URL canónica no coincide'),'disabled-service-running':tr('a disabled service is running','hay un servicio deshabilitado en ejecución'),'service-not-running':tr('a required service is stopped','hay un servicio requerido detenido'),'service-unhealthy':tr('a service health check is failing','falla la comprobación de salud'),'restart-policy':tr('a service restart policy differs','la política de reinicio no coincide')};
   $('serviceLifecycleResult').textContent=result.state==='needs-review'?states[result.state]+(result.issues||[]).map(x=>issueLabels[x]||tr('unknown configuration issue','problema de configuración desconocido')).join('; '):states[result.state]||tr('Operation completed.','Operación completada.');
  }catch(e){$('serviceLifecycleResult').textContent=tr('Operation needs review; refresh before retrying.','La operación requiere revisión; actualiza antes de reintentar.');throw e}
  finally{finished=true;if(['configure-dns-preferences','configure-app-preference'].includes(operation))clearServiceSettings();if(operation==='configure-nextcloud'){$('serviceNextcloudSettings').reset();$('serviceNextcloudCurrent').textContent=''}if(poll!==null)clearInterval(poll);$('serviceProgress').textContent='';$('serviceDns').value='';$('serviceSoulseekUsername').value='';$('serviceSoulseekPassword').value='';$('serviceConfigure').reset();$('serviceDnsSettings').reset();try{await refreshServiceCatalog()}catch{}}
  try{await loadManagement()}catch{}
 });
}
$('serviceInstall').onclick=()=>{const extras={dns_password:$('serviceDns').value};if($('serviceGroup').value==='soulseek'){Object.assign(extras,{network_username:$('serviceSoulseekUsername').value,network_password:$('serviceSoulseekPassword').value})}lifecycleOperation('install-service',extras)};
$('serviceSoulseekApply').onclick=()=>lifecycleOperation('configure-soulseek',{network_username:$('serviceSoulseekUsername').value,network_password:$('serviceSoulseekPassword').value});
$('serviceResume').onclick=()=>lifecycleOperation('resume-service-install',{dns_password:$('serviceDns').value});
$('servicePause').onclick=()=>lifecycleOperation('pause-service-install');
$('serviceRetire').onclick=()=>lifecycleOperation('retire-service');
$('serviceTest').onclick=()=>lifecycleOperation('test-service-connection');
$('serviceValidate').onclick=()=>lifecycleOperation('validate-service-configuration');
$('serviceConfigRecover').onclick=()=>{
 if(!confirm(tr('Restore the previously working application configuration?','¿Restaurar la configuración anterior de la aplicación?')))return;
 action(async()=>{
  try{await managementApi({action:'recover-service-configuration',consent:true});$('serviceLifecycleResult').textContent=tr('Previous configuration restored.','Configuración anterior restaurada.')}
  finally{await refreshServiceCatalog()}
 });
};
function clearServiceSettings(){
 $('serviceSettingsSummary').replaceChildren();
 $('serviceAppPreferenceValue').value='';
 $('serviceAppPreferenceApply').disabled=true;
 $('serviceDnsPreferences').reset();
 $('serviceDnsPreferencesApply').disabled=true;
}
$('serviceAppPreferenceRead').onclick=()=>action(async()=>{
 const group=$('serviceGroup').value;
 const result=await managementApi({action:'read-app-preference',group,consent:true});
 if(result.state!=='settings'||result.group!==group||!appPreferences[group]?.options.some(([v])=>v===result.settings?.preference))throw Error('Preference unavailable');
 if(group!==$('serviceGroup').value)return;
 $('serviceAppPreferenceValue').value=result.settings.preference;
 $('serviceAppPreferenceApply').disabled=false;
});
$('serviceAppPreference').onsubmit=e=>{
 e.preventDefault();
 if($('serviceAppPreferenceApply').disabled||!appPreferences[$('serviceGroup').value]||!$('serviceAppPreference').reportValidity())return;
 lifecycleOperation('configure-app-preference',{value:$('serviceAppPreferenceValue').value});
};
const appSettingLabels={
 catalog_scan_automatic:['Automatic library scanning','Escaneo automático de biblioteca'],
 native_account_management_closed:['Alternate account management closed','Gestión alternativa de cuentas cerrada'],
 soulseek_connected:['Soulseek integration configured','Integración Soulseek configurada'],
 invidious_connected:['Invidious integration configured','Integración Invidious configurada'],
 tmdb_configured:['TMDB key configured','Clave TMDB configurada'],
 indexer_configured:['Prowlarr key configured','Clave Prowlarr configurada'],
 private_https:['Private HTTPS enabled','HTTPS privado activado'],
 local_machine_learning:['Local machine learning','Aprendizaje automático local'],
 local_database:['Local database','Base de datos local'],
 registration_closed:['Public registration closed','Registro público cerrado'],
 admin_disabled:['Vault administration disabled','Administración de bóveda desactivada'],
 dhcp_disabled:['DHCP disabled','DHCP desactivado'],
 local_sqlite:['Local SQLite storage','Almacenamiento SQLite local'],
 network_account_configured:['Network account configured','Cuenta de red configurada'],
 remote_configuration_closed:['Remote configuration closed','Configuración remota cerrada'],
 statistics_disabled:['Statistics disabled','Estadísticas desactivadas'],
 companion_read_only:['Companion filesystem read-only','Sistema de archivos del companion de solo lectura']
};
$('serviceInspectSettings').onclick=()=>action(async()=>{
 const group=$('serviceGroup').value;
 const result=await managementApi({action:'inspect-service-settings',group,consent:true});
 if(result.state!=='settings'||result.group!==group||!result.settings)throw Error('Settings unavailable');
 if(group!==$('serviceGroup').value)return;
 $('serviceSettingsSummary').replaceChildren();
 for(const [key,value] of Object.entries(result.settings)){
  if(!Object.hasOwn(appSettingLabels,key)||typeof value!=='boolean')continue;
  const term=document.createElement('dt'),detail=document.createElement('dd');
  term.textContent=tr(...appSettingLabels[key]);detail.textContent=value?tr('Yes','Sí'):tr('No','No');
  $('serviceSettingsSummary').append(term,detail);
 }
});
$('serviceDnsPreferencesRead').onclick=()=>action(async()=>{
 const result=await managementApi({action:'read-service-settings',group:'dns',consent:true});
 if(result.state!=='settings'||result.group!=='dns'||typeof result.settings?.dnssec!=='boolean'||![0,1,2,3].includes(result.settings.privacy))throw Error('Settings unavailable');
 if($('serviceGroup').value!=='dns')return;
 $('serviceDnssec').value=String(result.settings.dnssec);
 $('serviceDnsPrivacy').value=String(result.settings.privacy);
 $('serviceDnsPreferencesApply').disabled=false;
});
$('serviceDnsPreferences').onsubmit=e=>{
 e.preventDefault();
 if($('serviceDnsPreferencesApply').disabled||$('serviceGroup').value!=='dns'||!$('serviceDnsPreferences').reportValidity())return;
 lifecycleOperation('configure-dns-preferences',{dnssec:$('serviceDnssec').value==='true',privacy:Number($('serviceDnsPrivacy').value)});
};
$('serviceNextcloudRead').onclick=()=>action(async()=>{
 const result=await managementApi({action:'read-service-settings',group:'files',consent:true});
 if(result.state!=='settings'||!result.settings)throw Error('Settings unavailable');
 const v=result.settings,unset=tr('Automatic / unset','Automático / sin configurar');
 $('serviceNextcloudCurrent').textContent=tr('Current: ','Actual: ')+[v.default_language||unset,v.default_phone_region||unset,v.default_locale||unset].join(' · ');
});
$('serviceNextcloudSettings').onsubmit=e=>{e.preventDefault();lifecycleOperation('configure-nextcloud',{language:$('serviceNextcloudLanguage').value,phone_region:$('serviceNextcloudRegion').value,locale:$('serviceNextcloudLocale').value})};
$('serviceDnsSettings').onsubmit=e=>{e.preventDefault();lifecycleOperation('configure-dns-password',{password:$('serviceDnsRotate').value})};
$('serviceUninstall').onclick=()=>lifecycleOperation('uninstall-service');
$('serviceReinstall').onclick=()=>lifecycleOperation('reinstall-service');
$('serviceRestore').onclick=()=>lifecycleOperation('restore-service');
$('serviceConfigure').onsubmit=e=>{e.preventDefault();lifecycleOperation('configure-service',{username:$('serviceOwner').value,email:$('serviceEmail').value,password:$('servicePassword').value})};


var guidedSshState={phase:'none'};
function renderGuidedSsh(){
 const s=guidedSshState||{phase:'none'},p=s.phase;
 const labels={none:tr('No request yet. Ask your technician to click Set up SSH support in Fleet.','Sin solicitud. Pide al técnico iniciar la configuración en Fleet.'),requested:tr('Fleet requested setup. Approve sending public keys only. No session starts.','Fleet solicitó la configuración. Autoriza solo el envío de claves públicas. No inicia una sesión.'),prepared:tr('Waiting for relay assignment. Check again after the technician worker runs.','Esperando asignación del relé. Consulta de nuevo.'),assigned:tr('Assignment received through your authenticated Fleet connection. Public keys are checked automatically. Approve configuration; no session starts.','Asignación recibida por la conexión autenticada de Fleet. Las claves se comprueban automáticamente. Autoriza la configuración; no inicia una sesión.'),configured:sshSupportState?.state==='standing'?tr('Setup complete. Administrator access is already authorized.','Configuración completa. El acceso de administrador ya está autorizado.'):tr('Setup complete. Choose administrator access or temporary diagnostics below.','Configuración completa. Elige acceso de administrador o diagnóstico temporal abajo.'),denied:tr('Setup declined. No session opened.','Configuración rechazada. No se abrió una sesión.'),error:s.message};
 $('sshGuidedStatus').textContent=labels[p]||tr('Check setup status.','Consulta el estado.');
 text('sshGuidedTitle','Guided setup from Fleet','Configuración guiada desde Fleet');
 text('sshGuidedCheck','Check guided setup','Consultar configuración');
 text('sshGuidedPrepare','Approve sending public keys','Autorizar envío de claves públicas');
 text('sshGuidedApply','Approve SSH configuration','Autorizar configuración SSH');
 text('sshGuidedDeny','Decline setup','Rechazar configuración');
 text('sshGuidedTechnicalTitle','Technical key details (optional)','Detalles técnicos de claves (opcional)');
 $('sshGuidedTechnical').hidden=!s.fingerprints;
 $('sshGuidedKeys').textContent=s.fingerprints?['Relay: '+s.relay,'Port: '+s.port,...Object.entries(s.fingerprints).map(([k,v])=>k+': '+v)].join('\n'):'';
 $('sshGuidedPrepare').hidden=p!=='requested';$('sshGuidedApply').hidden=p!=='assigned';$('sshGuidedDeny').hidden=!['requested','prepared','assigned'].includes(p);
 for(const id of ['sshGuidedCheck','sshGuidedPrepare','sshGuidedApply','sshGuidedDeny'])$(id).disabled=busy||fleetState!=='enabled';
}
async function guidedAction(kind){
 const q={action:kind};
 if(kind!=='guided-status'){q.request=guidedSshState.request;q.consent=true;if(kind==='guided-apply')q.digest=guidedSshState.digest;}
 try{guidedSshState=await api({action:'ssh_support',request:q});if(guidedSshState.phase==='configured')await refreshSshSupport();}
 catch{guidedSshState={phase:'error',message:tr('Guided setup unavailable. Check enrollment and Fleet version.','Configuración no disponible. Revisa inscripción y versión de Fleet.')};}
 renderGuidedSsh();
}
$('sshGuidedCheck').onclick=()=>action(()=>guidedAction('guided-status'));
$('sshGuidedPrepare').onclick=()=>action(async()=>{if(confirm(tr('Send this appliance’s public keys to enrolled Fleet? No SSH session will start.','¿Enviar claves públicas a Fleet? No inicia una sesión SSH.')))await guidedAction('guided-prepare')});
$('sshGuidedApply').onclick=()=>action(async()=>{if(confirm(tr('Configure the authenticated Fleet SSH assignment? Host keys will be checked automatically on connection. No access starts yet.','¿Configurar la asignación SSH autenticada de Fleet? Las claves se verificarán automáticamente al conectar. Aún no se abrirá el acceso.')))await guidedAction('guided-apply')});
$('sshGuidedDeny').onclick=()=>action(()=>guidedAction('guided-deny'));

window.addEventListener('DOMContentLoaded',async()=>{token=savedSession();if(!token){$('unlock').hidden=false;return}busy=true;render();try{await enterOwner(await auth({action:'session'}))}catch(e){if(e.status===401||!token){forgetSession();lockView()}else{$('unlock').hidden=false;text('status','Unable to restore session. Reload when the appliance is online.','No se pudo restaurar la sesión. Recarga cuando el equipo esté conectado.')}}finally{busy=false;render()}});

function updateWorkspaceNav(){
 const path=location.pathname;
 updatesPage=path==='/updates'||location.hash==='#updates';managementPage=path==='/management';
 document.body.classList.toggle('updates-workspace',updatesPage);
 document.body.classList.toggle('management-workspace',managementPage);
 document.body.classList.toggle('storage-workspace',path==='/storage');
 const account=path==='/account',signedIn=!!token&&!$('tools').hidden;
 // Keep the Account page below the persistent navigation after authentication;
 // the bootstrap credential form remains accessible before sign-in.
 if(account&&signedIn){$('tools').append($('ownerCredentials'),$('supportPermissions'))}else{const tools=$('tools');tools.before($('ownerCredentials'),$('supportPermissions'))}
 document.body.classList.toggle('account-workspace',account);
 $('supportPermissions').hidden=!(account&&signedIn);
 if(signedIn){if(account&&$('ownerCredentials').hidden)showCredentials(false);else if(!account){$('ownerCredentials').hidden=true;$('ownerCredentials').reset()}}
 
 $('storageManager').hidden=path!=='/storage';
 for(const id of ['ownerView','updateView','managementView','storageView','editOwnerCredentials']){
  const a=$(id);if(a.pathname===path)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');
 }
 const nav=document.querySelector('.workspace-toolbar'),active=nav.querySelector('[aria-current=page]');$('ownerHeaderContext').textContent=active?.textContent||tr('Owner tools','Herramientas del propietario');
 if(active){nav.style.setProperty('--active-y',active.offsetTop+'px');nav.style.setProperty('--active-height',active.offsetHeight+'px')}
}
async function navigateWorkspace(){
 updateWorkspaceNav();render();window.dispatchEvent(new Event('jobbi-workspace'));
 if(!token||$('tools').hidden)return;
 if(managementPage){try{await loadManagement()}catch{text('managementNotice','Management unavailable.','Administración no disponible.')}}
 if(updatesPage){try{await loadUpdateCenter();await refreshHostUpdate()}catch{text('releaseInfo','Update status unavailable.','No se pudo consultar el estado.')}}
 if(location.pathname==='/account')await loadSupportPermissions();
}
for(const id of ['ownerView','updateView','managementView','storageView','editOwnerCredentials']){
 $(id).addEventListener('click',e=>{if(e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||e.button!==0||!token)return;e.preventDefault();if(busy)return;history.pushState(null,'',$(id).href);navigateWorkspace();window.scrollTo({top:0,behavior:'instant'})});
}
window.addEventListener('popstate',navigateWorkspace);
window.addEventListener('resize',updateWorkspaceNav);
updateWorkspaceNav();

;(()=>{const header=document.querySelector('header');if(!header)return;
 const button=document.createElement('button');button.type='button';button.id='themeToggle';header.append(button);
 let theme='system';try{theme=localStorage.getItem('jobbi-home-theme')||'system'}catch{}
 function apply(){if(theme==='system')delete document.documentElement.dataset.theme;else document.documentElement.dataset.theme=theme;
 const spanish=document.documentElement.lang==='es';
 button.textContent=theme==='system'?(spanish?'Tema: sistema':'Theme: system'):theme==='dark'?(spanish?'Tema: oscuro':'Theme: dark'):(spanish?'Tema: claro':'Theme: light');}
 button.onclick=()=>{theme=theme==='system'?'dark':theme==='dark'?'light':'system';try{localStorage.setItem('jobbi-home-theme',theme)}catch{}apply()};
 new MutationObserver(apply).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});apply();
})();

async function loadSupportPermissions(){
 try{const state=await api({action:'ssh_support',request:{action:'automatic-status'}});$('fleetAutoSupport').checked=state.enabled===true;$('fleetAutoSupport').disabled=!state.enrolled; text('fleetAutoSupportStatus',state.enrolled?'':'Enroll with Fleet to enable support. ',state.enrolled?'':'Inscríbete en Fleet para activar el soporte. ')}catch{text('fleetAutoSupportStatus','Support settings unavailable.','Configuración de soporte no disponible.')}
}
$('fleetAutoSupport').onchange=async()=>{const input=$('fleetAutoSupport'),enabled=input.checked;if(!confirm(enabled?tr('Allow the enrolled JobbiSoft technician persistent administrative SSH access after Fleet verifies its assignment?','¿Permitir acceso SSH administrativo persistente al técnico inscrito después de verificar su asignación?'):tr('Withdraw automatic access and stop the technician connection?','¿Retirar el acceso automático y cerrar la conexión del técnico?'))){input.checked=!enabled;return}input.disabled=true;try{await api({action:'ssh_support',request:{action:'automatic-consent',enabled,consent:true}})}catch{text('fleetAutoSupportStatus','Permission change failed.','No se pudo cambiar el permiso.')}finally{await loadSupportPermissions()}};
