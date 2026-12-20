// A procedural sphere of luminous latitude lines, projected from 3D.
function createVoiceOrb(canvas) {
  const ctx=canvas.getContext('2d'), reduce=matchMedia('(prefers-reduced-motion: reduce)')
  let visible=true, paused=reduce.matches, frame=0, last=0, t=0, state=0, tilt=0, target=0
  const tau=Math.PI*2
  function paint(){
    const w=canvas.width,h=canvas.height,r=Math.min(w,h)*.365
    ctx.clearRect(0,0,w,h)
    ctx.save()
    ctx.translate(w/2,h/2)
    ctx.rotate(-.42+tilt)
    ctx.globalCompositeOperation='lighter'
    const glow=ctx.createRadialGradient(0,0,0,0,0,r*1.3)
    glow.addColorStop(0,'#07183822');glow.addColorStop(.68,'#1459ef45');glow.addColorStop(.8,'#378cff42');glow.addColorStop(1,'#053aff00')
    ctx.fillStyle=glow;ctx.fillRect(-2*r,-2*r,4*r,4*r)
    const intensity=[.11,.21,.07,.14][state]
    for(let i=1;i<112;i++){
      const a=Math.PI*i/112, s=Math.sin(a), c=Math.cos(a)
      ctx.beginPath()
      for(let j=0;j<=154;j++){
        const b=tau*j/154, z=s*Math.sin(b), x=s*Math.cos(b)
        const ripple=intensity*Math.sin(3*b+5*a+t)*s*s+.045*Math.cos(6*a-t)
        const y=c+ripple+.19*Math.sin(x*3+t*.65)*s*s
        const scale=r*(1+.1*z+.055*Math.cos(3*a+t))
        ctx.lineTo(x*scale,(y*.93+z*.368)*scale)
      }
      ctx.strokeStyle='hsla('+(178+75*i/112+12*Math.sin(a*7+t))+',98%,64%,'+(.24+.28*Math.pow(Math.cos(5*a+t*.7),6))+')'
      ctx.lineWidth=Math.max(.85,r*.0044);ctx.stroke()
    }
    ctx.restore()
  }
  function loop(now){
    frame=0
    if(paused||!visible||document.hidden)return
    if(now-last>=32){t+=Math.min(50,now-last)*(state===1?.002:.00072);last=now;tilt+=(target-tilt)*.12;paint()}
    frame=requestAnimationFrame(loop)
  }
  function sync(){
    cancelAnimationFrame(frame)
    if(!paused&&visible&&!document.hidden)frame=requestAnimationFrame(loop)
  }
  new ResizeObserver(()=>{
    const d=Math.min(1.6,devicePixelRatio)
    canvas.width=canvas.clientWidth*d;canvas.height=canvas.clientHeight*d;paint()
  }).observe(canvas)
  new IntersectionObserver(([entry])=>{visible=entry.isIntersecting;sync()}).observe(canvas)
  document.addEventListener('visibilitychange',sync)
  canvas.onpointermove=e=>target=(e.offsetX/canvas.clientWidth-.5)*.55
  canvas.onpointerleave=()=>target=0
  return {pause(value){paused=value;sync()},setState(value){state=value;paint()}}
}
