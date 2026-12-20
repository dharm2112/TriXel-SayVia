const $=s=>document.querySelector(s),orb=createVoiceOrb($('canvas'))
const motion=$('#motion'),mq=matchMedia('(prefers-reduced-motion: reduce)')
function pause(value){
  orb.pause(value);document.body.classList.toggle('paused',value)
  motion.textContent=value?'Play orb':'Pause motion';motion.setAttribute('aria-pressed',value)
}
pause(mq.matches);mq.onchange=e=>pause(e.matches);motion.onclick=()=>pause(!document.body.classList.contains('paused'))
const conversation={
 en:[['How can I<br>help you today?','Try a sample appointment conversation.<br>No microphone needed.','Try voice demo'],['Listening…','“I’d like to see a doctor tomorrow.”','See reply'],['Morning or<br>afternoon?','“Morning, please.”','See times'],['9 or 11 am?','In the app, you would choose a time<br>and review the details before booking.','Start again']],
 hi:[['मैं आपकी कैसे<br>मदद करूँ?','यह सिर्फ़ एक उदाहरण है।','डेमो देखें'],['सुन रही हूँ…','“मुझे कल डॉक्टर से मिलना है।”','जवाब देखें'],['सुबह या दोपहर?','“सुबह।”','समय देखें'],['सुबह 9 या 11 बजे?','यह केवल एक उदाहरण है।','फिर से देखें']],
 gu:[['હું તમારી કેવી રીતે<br>મદદ કરું?','આ માત્ર એક ઉદાહરણ છે.','ડેમો જુઓ'],['સાંભળી રહી છું…','“મારે કાલે ડૉક્ટરને મળવું છે.”','જવાબ જુઓ'],['સવારે કે બપોરે?','“સવારે.”','સમય જુઓ'],['સવારે 9 કે 11 વાગ્યે?','આ માત્ર એક ઉદાહરણ છે.','ફરી જુઓ']]
}
let turn=0
function say(){
 const lang=$('#lang').value,[q,h,b]=conversation[lang][turn]
 $('.copy').lang=lang;$('.signal').lang='en';$('#question').innerHTML=q;$('#hint').innerHTML=h;$('#speak span').textContent=b;orb.setState(turn)
}
$('#speak').onclick=()=>{turn=(turn+1)%4;say()};$('#lang').onchange=()=>{turn=0;say()}
const scenes=[
 ['Your place in line','Keep the ticket number still. Change only the waiting count and next instruction, so patients can spot the update immediately.',4],
 ['Find the right floor','Lift the selected floor and keep the route in plain text. A first-time visitor can follow the directions without rotating a map.',3],
 ['Hear it, then review it','Separate the transcript from confirmed information. Let the doctor correct an uncertain word before accepting a draft.',3],
 ['Check before handover','Keep the order visible and explain a mismatch in words. A successful scan still leaves the handover decision with the pharmacist.',3]
]
let mode=0,step=0
const tabs=Array.from(document.querySelectorAll('#tabs button'))
tabs.forEach((b,i)=>b.onclick=()=>{mode=i;step=0;show()})
$('#step').onclick=()=>{step=(step+1)%scenes[mode][2];show()}
function show(){
 tabs.forEach((b,i)=>b.setAttribute('aria-pressed',i===mode))
 const [title,copy,count]=scenes[mode]
 $('h3').textContent=title;$('.explain p').textContent=copy
 $('#step').textContent=step===count-1?'Replay example':[['Call next','Call next','Call next'],['Show first floor','Show second floor'],['View transcript','Review correction'],['Try wrong pack','Try matching pack']][mode][step]
 const example=$('#example')
 if(mode===0){
  if(!example.querySelector('#count'))example.innerHTML='<div class="paper"><div class="row">Your ticket <small>Example</small></div><b>A-104</b><hr><div id="count"></div></div>'
  $('#count').innerHTML='<div class="pop"><strong>'+['3 people ahead','2 people ahead','1 person ahead','You’re next'][step]+'</strong><small>'+(step===0?'Check back here for updates.':'Please stay near the waiting area.')+'</small></div>'
 }else if(mode===1){
   if(!example.querySelector('.building'))example.innerHTML='<div><div class="building">'+[2,1,0].map(i=>'<div class="floor" style="top:'+(120-i*56)+'px"></div>').join('')+'<span></span></div><div id="route"></div></div>'
   document.querySelectorAll('.floor').forEach((f,i)=>f.classList.toggle('active',2-i===step))
   $('.building span').style.top=(180-step*56)+'px';$('.building span').textContent=['G','1','2'][step]
   $('#route').textContent=['Reception · Straight from entrance','Clinic · Turn left at the lift','Imaging · Turn right at the lift'][step]
 }else if(mode===2)example.innerHTML='<div class="paper"><div class="row"><img src="photos/avatar-2.jpg" alt="">Consultation draft</div><hr><div class="pop">'+['Dictation ready','“Follow up on <mark>Friday?</mark>”','“Follow up on Friday.”'][step]+'<em>'+['Microphone off','Confirm the highlighted word','Correction reviewed'][step]+'</em></div><small>Example only · Unsigned draft</small></div>'
 else example.innerHTML='<div class="paper">Dispensing check<hr>Expected pack &nbsp; <strong>RX-240</strong><div class="pop"><em style="color:'+(step===1?'#9c381c':'#185f52')+'">'+['Waiting for scan','RX-204 · Mismatch','RX-240 · Code matches'][step]+'</em><small>'+['Compare the pack with the order.','Stop and check the pack again.','Verify patient and quantity before handover.'][step]+'</small></div></div>'
}
show()
const photos=[
 ['hospital-editorial','Arrival','Use the central aisle to lead the eye toward directions.'],
 ['pexels-7578803','Consultation','Keep both faces in frame for a visit overview.'],
 ['patient-pip','At home','Pair with the private tracker introduction.'],
 ['pexels-7089401','Clinical notes','Use above a staff training guide.'],
 ['doctor-hero','Welcome','Keep the full face visible in a split landing hero.'],
 ['pexels-5215024','Care team','Try a close crop for a staff introduction.'],
 ['pexels-8460094','Experience','Try a vertical editorial feature about the team.'],
 ['pexels-3683098','Pharmacy','Use yellow for editorial contrast away from dispensing checks.'],
 ['avatar-1','Portrait A','Test the directory avatar crop.'],
 ['avatar-2','Portrait B','Test the consultation header crop.'],
 ['avatar-3','Portrait C','Test the provider selection crop.'],
 ['pexels-263402','Emergency entrance','Use for wayfinding research only. Show real signs in production.']
]
const modal=$('dialog')
photos.forEach(([id,title,tip])=>{
 const btn=document.createElement('button'),url='photos/'+id+'.jpg'
 btn.innerHTML='<img loading="lazy" src="'+url+'" alt=""><span>'+title+'</span>'
 btn.onclick=()=>{
  $('dialog img').src=url;$('dialog img').alt=title
  const external=id.startsWith('pexels')
  $('dialog p').textContent=title+' · '+tip
  $('dialog a').href=external?'https://www.pexels.com/photo/'+id.slice(7)+'/':url
  $('dialog a').textContent=external?'Pexels · '+id.slice(7):'SayVia project · Original file'
  modal.showModal()
 }
 $('#grid').append(btn)
})
$('#close').onclick=()=>modal.close()
const sources=[
 ['Three.js · Glass','Study how light passes through a 3D object for a softer orb.','threejs.org/examples/webgl_materials_physical_transmission.html'],
 ['Three.js · CSS 3D','Explore spatial arrangements for floor selection.','threejs.org/examples/css3d_periodictable.html'],
 ['Spline','Prototype a hospital cutaway before committing to a model.','spline.design/'],
 ['Rive','Explore state-driven icons for listening and confirmation.','rive.app/marketplace/'],
 ['GSAP · Flip','Keep a chosen doctor visible as the directory becomes a booking.','gsap.com/docs/v3/Plugins/Flip/'],
 ['GSAP · matchMedia','Adjust timelines for smaller screens and motion preferences.','gsap.com/docs/v3/GSAP/gsap.matchMedia()/'],
 ['React Bits','Study short content entrances for a single confirmed update.','reactbits.dev/animations/animated-content'],
 ['Lucide','Use consistent microphone, ticket and navigation symbols.','lucide.dev/icons/'],
 ['NHS design system','Study form errors, clear instructions and confirmation patterns.','service-manual.nhs.uk/design-system/components'],
 ['Radix · Dialog','Check keyboard focus and dismissal behavior for review panels.','www.radix-ui.com/primitives/docs/components/dialog'],
 ['Apple accessibility','Explore alternatives for sight, hearing, mobility and speech.','www.apple.com/accessibility/'],
 ['W3C · Motion','Keep spatial effects optional. Preserve every instruction in text.','www.w3.org/WAI/WCAG22/Understanding/animation-from-interactions.html'],
 ['W3C · Targets','Review spacing between language and booking controls.','www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html'],
 ['Pexels · License','Review permitted uses before publishing any reference photography.','www.pexels.com/license/']
]
$('#links').innerHTML=sources.map(([name,note,link])=>'<a target="_blank" rel="noopener" href="https://'+link+'">'+name+' ↗<small>'+note+'</small></a>').join('')
