'use strict';
const $=id=>document.getElementById(id);
const lineIcons={"music":"M9 18V5l12-2v13M9 18a3 2 0 1 1-6 0 3 2 0 0 1 6 0Zm12-2a3 2 0 1 1-6 0 3 2 0 0 1 6 0Z","movies":"M4 5h16v14H4zM9 9l6 3-6 3z","photos":"M3 4h18v16H3zM3 17l6-6 5 5 3-3 4 4M15 8h.01","files":"M3 6h7l2 3h9v11H3z","passwords":"M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4M12 15v2","tasks":"M5 3h14v18H5zM8 9l2 2 4-4M8 16h8","dns":"M12 3 4 6v6c0 4 4 7 8 9 4-2 8-5 8-9V6zM9 12l2 2 4-4","remote":"M8 6h8M8 18h8M4 8v8m16-8v8M4 12h16M7 9l-3 3 3 3m10-6 3 3-3 3","monitor":"M3 4h18v13H3zM8 21h8m-4-4v4M6 11h3l2-4 3 7 2-3h2","navidrome":"M4 4h16v16H4zM12 8a4 4 0 1 0 0 8 4 4 0 1 0 0-8Z","hardware":"M5 3h14v18H5zM8 7h8M8 11h8m0 6h.01","hdd":"M4 5h16v14H4zM7 15h10m-1-6h.01","overview":"M3 10l9-7 9 7v11H3zM9 21v-8h6v8","costing":"M12 2v20M17 7H9a3 3 0 0 0 0 6h6a3 3 0 0 1 0 6H7","orders":"M6 3h12v18H6zM9 8h6M9 12h6M9 16h3","installation":"M4 4h16v16H4zM8 8h8M8 12h8M8 16h4","support":"M4 13v-2a8 8 0 0 1 16 0v2M4 12h3v6H4zM17 12h3v6h-3zM20 18v2h-6","documents":"M5 3h9l5 5v13H5zM14 3v5h5M8 13h8m-8 4h6"};
function lineIcon(id){const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg'),p=document.createElementNS(ns,'path'),paths={"overview":"M19 21H5C4.44772 21 4 20.5523 4 20V11L1 11L11.3273 1.6115C11.7087 1.26475 12.2913 1.26475 12.6727 1.6115L23 11L20 11V20C20 20.5523 19.5523 21 19 21ZM6 19H18V9.15745L12 3.7029L6 9.15745V19Z","orders":"M6.50488 2H17.5049C17.8196 2 18.116 2.14819 18.3049 2.4L21.0049 6V21C21.0049 21.5523 20.5572 22 20.0049 22H4.00488C3.4526 22 3.00488 21.5523 3.00488 21V6L5.70488 2.4C5.89374 2.14819 6.19013 2 6.50488 2ZM19.0049 8H5.00488V20H19.0049V8ZM18.5049 6L17.0049 4H7.00488L5.50488 6H18.5049ZM9.00488 10V12C9.00488 13.6569 10.348 15 12.0049 15C13.6617 15 15.0049 13.6569 15.0049 12V10H17.0049V12C17.0049 14.7614 14.7663 17 12.0049 17C9.24346 17 7.00488 14.7614 7.00488 12V10H9.00488Z","customers":"M2 22C2 17.5817 5.58172 14 10 14C14.4183 14 18 17.5817 18 22H16C16 18.6863 13.3137 16 10 16C6.68629 16 4 18.6863 4 22H2ZM10 13C6.685 13 4 10.315 4 7C4 3.685 6.685 1 10 1C13.315 1 16 3.685 16 7C16 10.315 13.315 13 10 13ZM10 11C12.21 11 14 9.21 14 7C14 4.79 12.21 3 10 3C7.79 3 6 4.79 6 7C6 9.21 7.79 11 10 11ZM18.2837 14.7028C21.0644 15.9561 23 18.752 23 22H21C21 19.564 19.5483 17.4671 17.4628 16.5271L18.2837 14.7028ZM17.5962 3.41321C19.5944 4.23703 21 6.20361 21 8.5C21 11.3702 18.8042 13.7252 16 13.9776V11.9646C17.6967 11.7222 19 10.264 19 8.5C19 7.11935 18.2016 5.92603 17.041 5.35635L17.5962 3.41321Z","hardware":"M4.50772 2.87597C4.57028 2.37554 4.99568 2 5.5 2H18.5C19.0043 2 19.4297 2.37554 19.4923 2.87597L20.9923 14.876C20.9974 14.9171 21 14.9585 21 15V21C21 21.5523 20.5523 22 20 22H4C3.44772 22 3 21.5523 3 21V15C3 14.9585 3.00258 14.9171 3.00772 14.876L4.50772 2.87597ZM6.38278 4L5.13278 14H18.8672L17.6172 4H6.38278ZM19 16H5V20H19V16ZM15 17H17V19H15V17ZM13 17H11V19H13V17Z","costing":"M4 2H20C20.5523 2 21 2.44772 21 3V21C21 21.5523 20.5523 22 20 22H4C3.44772 22 3 21.5523 3 21V3C3 2.44772 3.44772 2 4 2ZM5 4V20H19V4H5ZM7 6H17V10H7V6ZM7 12H9V14H7V12ZM7 16H9V18H7V16ZM11 12H13V14H11V12ZM11 16H13V18H11V16ZM15 12H17V18H15V12Z","installation":"M5.32943 3.27158C6.56252 2.8332 7.9923 3.10749 8.97927 4.09446C10.1002 5.21537 10.3019 6.90741 9.5843 8.23385L20.293 18.9437L18.8788 20.3579L8.16982 9.64875C6.84325 10.3669 5.15069 10.1654 4.02952 9.04421C3.04227 8.05696 2.7681 6.62665 3.20701 5.39332L5.44373 7.63C6.02952 8.21578 6.97927 8.21578 7.56505 7.63C8.15084 7.04421 8.15084 6.09446 7.56505 5.50868L5.32943 3.27158ZM15.6968 5.15512L18.8788 3.38736L20.293 4.80157L18.5252 7.98355L16.7574 8.3371L14.6361 10.4584L13.2219 9.04421L15.3432 6.92289L15.6968 5.15512ZM8.97927 13.2868L10.3935 14.7011L5.09018 20.0044C4.69966 20.3949 4.06649 20.3949 3.67597 20.0044C3.31334 19.6417 3.28744 19.0699 3.59826 18.6774L3.67597 18.5902L8.97927 13.2868Z","support":"M19.9381 8H21C22.1046 8 23 8.89543 23 10V14C23 15.1046 22.1046 16 21 16H19.9381C19.446 19.9463 16.0796 23 12 23V21C15.3137 21 18 18.3137 18 15V9C18 5.68629 15.3137 3 12 3C8.68629 3 6 5.68629 6 9V16H3C1.89543 16 1 15.1046 1 14V10C1 8.89543 1.89543 8 3 8H4.06189C4.55399 4.05369 7.92038 1 12 1C16.0796 1 19.446 4.05369 19.9381 8ZM3 10V14H4V10H3ZM20 10V14H21V10H20ZM7.75944 15.7849L8.81958 14.0887C9.74161 14.6662 10.8318 15 12 15C13.1682 15 14.2584 14.6662 15.1804 14.0887L16.2406 15.7849C15.0112 16.5549 13.5576 17 12 17C10.4424 17 8.98882 16.5549 7.75944 15.7849Z","documents":"M21 8V20.9932C21 21.5501 20.5552 22 20.0066 22H3.9934C3.44495 22 3 21.556 3 21.0082V2.9918C3 2.45531 3.4487 2 4.00221 2H14.9968L21 8ZM19 9H14V4H5V20H19V9ZM8 7H11V9H8V7ZM8 11H16V13H8V11ZM8 15H16V17H8V15Z","monitor":"M10 6V8H5V19H16V14H18V20C18 20.5523 17.5523 21 17 21H4C3.44772 21 3 20.5523 3 20V7C3 6.44772 3.44772 6 4 6H10ZM21 3V11H19L18.9999 6.413L11.2071 14.2071L9.79289 12.7929L17.5849 5H13V3H21Z"};for(const [k,v] of Object.entries({viewBox:'0 0 24 24',fill:'currentColor','aria-hidden':'true'}))svg.setAttribute(k,v);p.setAttribute('d',paths[id]||paths.hardware);svg.append(p);return svg}

let init,costResult,editing=null,orders=[],fleetRows=[],fleetStatus='not_configured';
const el=(tag,text,cls)=>{const x=document.createElement(tag);if(text!==undefined)x.textContent=text;if(cls)x.className=cls;return x};
function notice(s){$('status').textContent=translate(s)}
async function api(path,data){const response=await fetch('/api/'+path,data===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-Jobbi-Request':'1'},body:JSON.stringify(data)});const j=await response.json();if(!response.ok)throw Error(j.error||'Request failed');return j}
function attempt(fn){return async(...args)=>{try{await fn(...args)}catch(e){notice(e.message)}}}
function link(url,label){const a=el('a',translate(label));try{const u=new URL(url);if(u.protocol==='https:'&&!u.username&&!u.password){a.href=u.href;a.target='_blank';a.rel='noopener noreferrer'}}catch{}return a}
function button(label,fn){const b=el('button',translate(label));b.type='button';b.onclick=attempt(fn);return b}
function formdata(id){return Object.fromEntries(new FormData($(id)))}
function fmt(n,cur){return new Intl.NumberFormat(uiLanguage==='es'?'es-MX':'en-US',{style:'currency',currency:cur}).format(Number(n))}
function currency(m){return m==='MX'?'MXN':'USD'}
function metric(target,label,value,icon){const d=el('div',undefined,'metric');if(icon){const badge=el('span',undefined,'tile-icon');badge.setAttribute('aria-hidden','true');badge.append(lineIcon(icon));d.append(badge)}d.append(el('small',translate(label)),el('strong',value));target.append(d)}
function tab(name){if(!['overview','costing','orders','installation','customers','documents'].includes(name))name='overview';for(const s of document.querySelectorAll('main>section'))s.hidden=s.id!==name;for(const b of document.querySelectorAll('nav button')){const active=b.dataset.tab===name;b.classList.toggle('active',active);if(active)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current')}const selected=document.querySelector('nav button.active');$('businessPageName').textContent=selected?.textContent?.trim()||'';if(location.hash!=='#'+name)history.replaceState(null,'','#'+name);window.scrollTo({top:0,behavior:'instant'})}
// Fleet is a separate, private administrator application, not a dashboard tab.
function fleetUrl(origin) {
  const url = new URL(origin);
  if(!['localhost','127.0.0.1'].includes(url.hostname))url.protocol = 'https:';
  url.port = '8795';
  return url.origin + '/';
}
$('fleetLink').href=fleetUrl(location.origin);
$('fleetLink').querySelector('.nav-icon').replaceChildren(lineIcon('monitor'));
document.querySelector('.business-brand').onclick=event=>{event.preventDefault();tab('overview')};
for(const b of document.querySelectorAll('nav button'))b.onclick=()=>tab(b.dataset.tab);tab(['overview','costing','orders','installation','customers','documents'].includes(location.hash.slice(1))?location.hash.slice(1):'overview');
for(const b of document.querySelectorAll('nav [data-tab]')){const id=b.dataset.tab;let slot=b.querySelector('span[aria-hidden]');if(!slot){slot=document.createElement('span');slot.setAttribute('aria-hidden','true');b.prepend(slot)}slot.className='nav-icon';slot.replaceChildren(lineIcon(id))}
$('overviewCustomers').onclick=()=>tab('customers');$('overviewOrders').onclick=()=>tab('orders');$('overviewNewOrder').onclick=()=>{tab('orders');$('orderPanel').open=true;$('clearOrder').click();$('orderPanel').scrollIntoView({block:'start'});$('order').elements.label.focus()};
function renderOrderBreakdown(){
 const host=$('orderBreakdown');host.replaceChildren();
 const delivered=orders.filter(o=>o.stage==='delivered').length;
 const total=orders.filter(o=>o.stage!=='cancelled').length;
 const chart=el('div',undefined,'order-health-visual'),ring=el('div',undefined,'order-ring');
 ring.setAttribute('role','img');ring.setAttribute('aria-label',translate('Delivered orders')+': '+delivered+' / '+total);
 ring.style.setProperty('--delivered-end',(total?100*delivered/total:0)+'%');
 const center=el('div');center.append(el('strong',delivered+'/'+total),el('small',translate('Delivered')));ring.append(center);
 const legend=el('div',undefined,'order-health-legend');
 const groups=[['Active orders',orders.filter(o=>!['delivered','cancelled'].includes(o.stage)).length],['Installations in progress',orders.filter(o=>o.stage==='installing').length],['Delivered',delivered]];
 for(const [label,count] of groups){const item=el('div',undefined,'breakdown-row'),heading=el('div',undefined,'breakdown-label'),track=document.createElement('progress');heading.append(el('span',translate(label)),el('strong',count));track.max=Math.max(1,total);track.value=count;track.setAttribute('aria-label',translate(label));item.append(heading,track);legend.append(item);}
 chart.append(ring,legend);host.append(chart);
}
function renderOverview(){renderOrderBreakdown();const box=$('overviewMetrics');box.replaceChildren();metric(box,'Active orders',orders.filter(o=>!['delivered','cancelled'].includes(o.stage)).length,'orders');metric(box,'Installations in progress',orders.filter(o=>o.stage==='installing').length,'installation');metric(box,'Fleet customers',fleetRows.filter(c=>!c.removed).length,'customers');metric(box,'Delivered',orders.filter(o=>o.stage==='delivered').length,'documents');$('overviewReminders').replaceChildren(...[...$('reminders').children].map(x=>x.cloneNode(true)));const recent=$('recentPayments');recent.replaceChildren();const payments=orders.flatMap(o=>o.transactions.map(t=>({...t,order:o.id,market:o.market}))).sort((a,b)=>String(b.recorded).localeCompare(String(a.recorded))).slice(0,4);if(payments.length){const table=el('table',undefined,'business-table'),head=el('thead'),header=el('tr'),body=el('tbody');for(const label of ['Order','Payment type','Amount','Date'])header.append(el('th',translate(label)));head.append(header);for(const p of payments){const row=el('tr');row.append(el('td',p.order),el('td',translate(p.kind)),el('td',fmt(p.amount/100,currency(p.market))),el('td',p.recorded));body.append(row)}table.append(head,body);recent.append(table)}else{const empty=el('div',undefined,'business-empty');const icon=el('span',undefined,'empty-icon');icon.setAttribute('aria-hidden','true');icon.append(lineIcon('costing'));empty.append(icon,el('strong',translate('No payments yet.')));recent.append(empty)}}
const opts=(s,rows)=>{s.replaceChildren();for(const [v,label] of rows)s.add(new Option(translate(label),v))};
function iso(){let x=new Date();return [x.getFullYear(),String(x.getMonth()+1).padStart(2,'0'),String(x.getDate()).padStart(2,'0')].join('-')}
$('payment').elements.date.value=iso();
$('cost').addEventListener('input',()=>{costResult=null;$('usePrice').disabled=true});
$('cost').onsubmit=attempt(async e=>{e.preventDefault();costResult=await api('cost',formdata('cost'));$('costResult').replaceChildren();for(const [key,label] of [['price','Proposed pre-tax price'],['cost','Estimated expenses'],['contribution','Contribution'],['minimum','Minimum target price']])metric($('costResult'),label,fmt(costResult[key],costResult.currency));metric($('costResult'),'Contribution margin',costResult.margin+'%');$('usePrice').disabled=false;notice('Calculation complete; verify tax and final agreed amount.')});
$('usePrice').onclick=()=>{if(!costResult)return;clearOrder();$('order').elements.market.value=costResult.currency==='MXN'?'MX':'US';$('order').elements.total.value=costResult.price;$('order').elements.months.value=$('cost').elements.months.value;tab('orders');$('orderPanel').open=true;notice('Pre-tax proposal copied; confirm agreed total before saving.')};
function clearOrder(){editing=null;$('order').reset();for(const n of ['id','market','total','label','months'])$('order').elements[n].disabled=false}
$('clearOrder').onclick=clearOrder;
async function loadOrders(){const workspace=await api('workspace');orders=workspace.orders;fleetRows=workspace.fleet;fleetStatus=workspace.fleet_status;renderFleet();refreshOperations();$('totals').replaceChildren();for(const m of ['US','MX']){const arr=orders.filter(x=>x.market===m);metric($('totals'),currency(m)+' net cash',fmt(arr.reduce((a,x)=>a+x.paid,0)/100,currency(m)));metric($('totals'),currency(m)+' unpaid original totals',fmt(arr.filter(x=>x.stage!=='cancelled').reduce((a,x)=>a+x.due,0)/100,currency(m)))}
const paymentSelection=$('payment').elements.id.value;opts($('payment').elements.id,orders.map(x=>[x.id,x.id+' · '+(x.label||currency(x.market))]));if(orders.some(o=>o.id===paymentSelection))$('payment').elements.id.value=paymentSelection;$('orderList').replaceChildren();
for(const x of orders){const c=el('article',undefined,'ordercard');c.id='order-'+x.id;const cur=currency(x.market);c.append(el('h3',x.id+' · '+(x.label||'No reference')),el('p',(x.stage||'No details')+' · '+cur+' · Opened '+x.opened),el('p','Agreed '+fmt(x.total/100,cur)+' | Net received '+fmt(x.paid/100,cur)+' | Unpaid '+fmt(x.due/100,cur)),el('p','Delivered: '+(x.delivered||'—')+' · Support ends: '+(x.support_end||'—')+' · Hardware warranty: '+(x.warranty_end||'—')+' · Installation warranty: '+(x.installation_warranty_end||'—')));
 const detail=el('details');detail.append(el('summary',translate('Payment history and notes')));if(x.note)detail.append(el('p',x.note));for(const t of x.transactions)detail.append(el('p',t.recorded+' · '+translate(t.kind)+' · '+fmt(t.amount/100,cur)));c.append(detail);if(x.fleet){c.append(fleetLink(x.fleet,'Open in Fleet'));if(x.fleet.removed)c.append(el('p',translate('Archived in Fleet'),'tag'));if(x.price_review)c.append(el('p',translate('Fleet sale terms differ from the original order. Review the agreement.'),'tag'))}
 c.append(button('Edit order details',()=>{clearOrder();$('orderPanel').open=true;editing=x.id;const f=$('order');for(const key of ['id','label','market','stage','delivered','months','hardware_condition','note'])if(x[key]!=null)f.elements[key].value=x[key];f.elements.total.value=(x.total/100).toFixed(2);for(const key of ['id','market','total'])f.elements[key].disabled=true;if(x.fleet){f.elements.label.disabled=true;f.elements.months.disabled=true;}f.scrollIntoView({behavior:'smooth'});notice('Editing '+x.id+'; original cash agreement cannot be changed here.')}));$('orderList').append(c)}}
$('order').onsubmit=attempt(async e=>{e.preventDefault();const data=formdata('order');if(editing){data.id=editing;const old=orders.find(o=>o.id===editing);if(old?.fleet){data.label=old.label;data.months=old.fleet.support;}}await api(editing?'order-update':'order',data);clearOrder();await loadOrders();notice('Order saved.')});
$('payment').onsubmit=attempt(async e=>{e.preventDefault();const submit=e.target.querySelector('button');if(submit.disabled)return;submit.disabled=true;try{await api('payment',formdata('payment'));e.target.reset();e.target.elements.date.value=iso();await loadOrders();notice('Payment recorded.')}finally{submit.disabled=false}});
let planResult=null;
function downloadText(name,text,mime='text/plain'){const url=URL.createObjectURL(new Blob([text],{type:mime}));const a=el('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
for(const [id,label] of Object.entries({music:'Music',movies:'Movies',photos:'Photos',files:'Files',passwords:'Passwords',tasks:'Tasks',monitor:'Monitoring',remote:'Remote access'})){const l=el('label');const c=el('input');c.type='checkbox';c.name='apps';c.value=id;c.checked=true;l.append(c,document.createTextNode(label));$('planApps').append(l)}
function refreshOperations(){const choices=orders.map(o=>[o.id,o.id+' · '+(o.label||o.market)]);for(const [id,optional] of [['planForm',true],['documentForm',false],['componentForm',false],['eventForm',false]]){const s=$(id).elements.order_id;const prev=s.value;opts(s,[...(optional?[['','No saved order']]:[]),...choices]);if([...s.options].some(x=>x.value===prev))s.value=prev}
refreshReceiptChoices();
$('reminders').replaceChildren();for(const o of orders){if(!o.fleet&&o.stage!=='delivered')continue;if(o.fleet?.removed)continue;for(const [k,label] of [['support_end','Support'],['warranty_end','Hardware warranty'],['installation_warranty_end','Installation warranty']]){if(!o[k])continue;const days=Math.ceil((Date.parse(o[k])-Date.parse(iso()))/86400000);if(days<=30&&days>=0)$('reminders').append(el('p',o.id+' · '+label+' ends in '+days+' days ('+o[k]+')'))}}renderInstallRecords();if(!$('reminders').children.length)$('reminders').append(el('p',translate('No recorded expiry in the next 30 days.')));renderOverview()}
$('planForm').onsubmit=attempt(async e=>{e.preventDefault();const d=formdata('planForm');d.apps=[...$('planApps').querySelectorAll('input:checked')].map(x=>x.value);d.mirror=e.target.elements.mirror.checked;planResult=await api('plan',d);$('planOutput').textContent=planResult.note+'\n\n'+planResult.commands;$('downloadPlan').disabled=false;$('downloadProfile').disabled=false;await loadPlans();notice('Plan generated; review and execute only on the customer host.')});
$('downloadPlan').onclick=()=>{if(planResult)downloadText(planResult.name+'-installation.txt',planResult.note+'\n\n'+planResult.commands)};
$('downloadProfile').onclick=()=>{if(planResult){const {name,apps,tz,port,tb,ram,mirror}=planResult;downloadText(name+'-usb-profile.json',JSON.stringify({schema:1,kind:'jobbi-install-profile',name,apps,tz,base_port:port,requestedTB:tb,ramGB:ram,mirror},null,2))}};
async function loadPlans(){const arr=await api('plans');$('savedPlans').replaceChildren();for(const x of arr){const p=el('p');p.append(document.createTextNode(x.order_id+' · '+x.plan.name+' · '+x.plan.tb+' TB '),button('View plan',()=>{$('planPanel').open=true;planResult=x.plan;$('planOutput').textContent=x.plan.note+'\n\n'+x.plan.commands;$('downloadPlan').disabled=false;$('downloadProfile').disabled=false}));$('savedPlans').append(p)}}
function refreshReceiptChoices(){
  const form=$('documentForm').elements;
  const receipt=form.kind.value==='receipt';
  form.transaction.parentElement.hidden=!receipt;
  form.transaction.required=receipt;
  const order=orders.find(row=>row.id===form.order_id.value);
  const previous=form.transaction.value;opts(form.transaction,(order?.transactions||[]).map(tx=>[tx.id,tx.recorded+' · '+translate(tx.kind)+' · '+fmt(tx.amount/100,currency(order.market))]));if([...form.transaction.options].some(x=>x.value===previous))form.transaction.value=previous;
}
$('documentForm').elements.order_id.onchange=refreshReceiptChoices;
$('documentForm').elements.kind.onchange=refreshReceiptChoices;
$('documentForm').onsubmit=attempt(async event=>{
  event.preventDefault();
  const data=formdata('documentForm');
  const response=await api('document',data);
  const bytes=Uint8Array.from(atob(response.pdf),character=>character.charCodeAt(0));
  downloadText(data.order_id+'-'+data.kind+'-'+data.lang+'.pdf',bytes,'application/pdf');
});

function renderInstallRecords(){
  $('componentList').replaceChildren();
  $('eventList').replaceChildren();
  for(const order of orders){
    for(const row of order.components){
      const label=order.id+' · '+row.component+' · '+row.provider+' · '+row.expires;
      $('componentList').append(el('p',label));
      const days=(Date.parse(row.expires)-Date.parse(iso()))/86400000;
      if(days>=0&&days<=30)$('reminders').append(el('p',label+' · '+days+' days / días'));
    }
    for(const row of order.installation_events){
      $('eventList').append(el('p',[order.id,row.recorded,row.step,row.result,row.note].filter(Boolean).join(' · ')));
    }
  }
}
for(const [id,endpoint] of [['componentForm','component'],['eventForm','installation-event']]){
  $(id).onsubmit=attempt(async event=>{
    event.preventDefault();
    await api(endpoint,formdata(id));
    await loadOrders();
    notice('Saved / Guardado');
  });
}
// Match Fleet's Auto / Light / Dark control, retaining saved preferences.
(()=>{const button=$('businessAppearance');if(!button)return;let theme='system';try{const saved=localStorage.getItem('jobbi-business-appearance');if(['system','light','dark'].includes(saved))theme=saved}catch{};
const apply=()=>{if(theme==='system'){delete document.documentElement.dataset.businessTheme;delete document.documentElement.dataset.theme}else{document.documentElement.dataset.businessTheme=theme;document.documentElement.dataset.theme=theme}
button.textContent=uiLanguage==='es'?('Apariencia: '+({system:'automática',light:'clara',dark:'oscura'}[theme])):('Appearance: '+({system:'Auto',light:'Light',dark:'Dark'}[theme]));
button.setAttribute('aria-label',translate('Change appearance'))};
button.onclick=()=>{theme=theme==='system'?'light':theme==='light'?'dark':'system';try{localStorage.setItem('jobbi-business-appearance',theme)}catch{}apply()};
document.addEventListener('jobbi-language',apply);apply()})();

function fleetLink(row,label,view='device'){
  const a=el('a',translate(label),'button');const url=new URL($('fleetLink').href);url.searchParams.set('view',view);url.searchParams.set('id',String(row.fleet_id));a.href=url.href;a.target='_blank';a.rel='noopener noreferrer';return a;
}
function renderFleet(){
  const status={connected:'Fleet synchronized',not_configured:'Fleet connection is not configured.',unavailable:'Fleet is unavailable. Showing last synchronized records.',demo:'Demo workspace — Fleet synchronization requires sign-in.'};
  $('fleetStatus').textContent=translate(status[fleetStatus]||status.not_configured);
  $('fleetCustomerStatus').textContent=$('fleetStatus').textContent;
  const active=fleetRows.filter(r=>!r.removed),pending=active.filter(r=>!r.order_id);
  $('applianceMetrics').replaceChildren();metric($('applianceMetrics'),'Fleet customers',active.length,'customers');metric($('applianceMetrics'),'Linked orders',active.length-pending.length,'orders');metric($('applianceMetrics'),'Pending orders',pending.length,'installation');
  const list=$('applianceList');list.replaceChildren();const query=$('fleetSearch').value.trim().toLowerCase();
  for(const row of active.filter(r=>[r.client,r.location,r.serial].some(x=>String(x).toLowerCase().includes(query)))){
    const card=el('article',undefined,'ordercard');card.append(el('h3',row.client),el('p',row.location),el('small',translate('Date sold')+': '+row.sold),el('p',row.services),el('p',translate('Support months')+': '+row.support+' · '+translate('Warranty months')+': '+row.warranty),fleetLink(row,'Open in Fleet'));
    if(row.order_id)card.append(button('View order',()=>{tab('orders');document.getElementById('order-'+row.order_id)?.scrollIntoView({block:'center'})}));else card.append(el('p',translate('Pending order'),'tag'));
    list.append(card);
  }
  if(!list.children.length)list.append(el('p',translate('No registered appliances.')));
  $('pendingFleet').replaceChildren();
  for(const row of pending){const card=el('article',undefined,'ordercard');card.append(el('h3',row.client),el('p',row.total?translate('Review matching existing order'):translate('Sale price needed')),fleetLink(row,'Edit sale in Fleet','edit'));
    const candidates=orders.filter(x=>!x.fleet);
    if(candidates.length&&fleetStatus==='connected'){const select=el('select');opts(select,[['','Choose existing order'],...candidates.map(o=>[o.id,o.id+' · '+(o.label||o.market)])]);select.setAttribute('aria-label',translate('Choose existing order'));card.append(select,button('Link existing order',async()=>{if(!select.value)throw Error(translate('Choose existing order'));if(!confirm(translate('Link this appliance to the selected order?')))return;await api('fleet-link',{fleet_id:row.fleet_id,order_id:select.value});await loadOrders()}))}
    $('pendingFleet').append(card);
  }
}
$('fleetSearch').oninput=renderFleet;
$('fleetRefresh').onclick=attempt(loadOrders);
document.addEventListener('jobbi-language',attempt(async()=>{$('businessPageName').textContent=document.querySelector('nav button.active')?.textContent?.trim()||'';await loadOrders();await loadPlans()}));
(async()=>{try{init=await api('init');if(init.fleet_origin)$('fleetLink').href=init.fleet_origin+'/';if(init.preview)document.title='JobbiSoft Business — Demo';await loadOrders();await loadPlans();setInterval(()=>{if(!document.hidden&&!document.activeElement?.closest('form')&&!document.activeElement?.closest('#pendingFleet'))loadOrders().catch(e=>notice(e.message))},60000)}catch(e){notice(e.message)}})();
