import { calendarDate } from "./api.js";

export function drawChart(canvas, current, previous) {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (!width || !height || !current.length) return;
  const ratio = devicePixelRatio || 1;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio,ratio);
  const start = 48, end = width-12, top = 10, bottom = height-25;
  const values = [...current,...previous].map(point => Number(point.value || 0));
  const high = Math.max(...values,1), low = Math.min(...values,0);
  const step = 10 ** Math.max(1,Math.floor(Math.log10((high-low)/4 || 1)));
  const ceiling = Math.ceil(high/step)*step;
  const floor = Math.floor(low/step)*step;
  const x = i => start+(end-start)*i/Math.max(1,current.length-1);
  const y = value => bottom-(bottom-top)*(value-floor)/(ceiling-floor || 1);
  ctx.font = "11px system-ui";
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  for (let i=0;i<=4;i++) {
    const value = floor+(ceiling-floor)*i/4;
    const position = y(value);
    ctx.strokeStyle = "#e9e9f4";
    ctx.beginPath();ctx.moveTo(start,position);ctx.lineTo(end,position);ctx.stroke();
    ctx.fillStyle = "#74798a";
    ctx.fillText(`₹${Math.abs(value) >= 1000 ? `${(value/1000).toLocaleString("en-IN",{maximumFractionDigits:1})}k` : Math.round(value)}`,start-7,position);
  }
  const trace = points => {
    ctx.beginPath();
    points.forEach((point,index) => {
      if (index) ctx.lineTo(x(index),y(point.value ?? 0));
      else ctx.moveTo(x(index),y(point.value ?? 0));
    });
  };
  if (previous.length) {
    trace(previous.slice(0,current.length));
    ctx.strokeStyle = "#b0a4e7";
    ctx.lineWidth = 1.8;
    ctx.setLineDash([4,4]);ctx.stroke();ctx.setLineDash([]);
  }
  trace(current);
  ctx.lineTo(x(current.length-1),bottom);ctx.lineTo(start,bottom);ctx.closePath();
  const gradient = ctx.createLinearGradient(0,top,0,bottom);
  gradient.addColorStop(0,"#8568f042");gradient.addColorStop(1,"#8568f005");
  ctx.fillStyle = gradient;ctx.fill();
  trace(current);ctx.strokeStyle = "#7053e7";ctx.lineWidth = 2.5;ctx.stroke();
  current.forEach((point,index) => {
    ctx.beginPath();ctx.arc(x(index),y(point.value ?? 0),3.5,0,Math.PI*2);
    ctx.fillStyle = "#fff";ctx.fill();ctx.strokeStyle = "#7053e7";ctx.lineWidth = 1.7;ctx.stroke();
    if (index % Math.max(1,Math.ceil(current.length/7)) !== 0) return;
    ctx.textAlign = index === current.length-1 ? "right" : index === 0 ? "left" : "center";
    ctx.fillStyle = "#74798a";
    ctx.fillText(calendarDate(point.day,{day:"numeric",month:"short"}),x(index),height-8);
  });
}

