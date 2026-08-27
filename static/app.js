let data=null, questions=[], order=[], current=0, answers={}, reviews=new Set(), timerId=null, secondsLeft=0, submitted=false, startedAt=0;
const $=id=>document.getElementById(id);
function fmt(s){s=Math.max(0,s);return String(Math.floor(s/60)).padStart(2,"0")+":"+String(s%60).padStart(2,"0")}
function storageKey(){return "online_exam_state_v8_"+(data?.title||"exam")}
function saveState(){if(!data||submitted)return;localStorage.setItem(storageKey(),JSON.stringify({title:data.title,order:order.map(q=>q.id),answers,reviews:[...reviews],current,secondsLeft,startedAt}))}
function clearState(){if(data)localStorage.removeItem(storageKey())}
function groupAwareSlice(n){
  if(n>=questions.length)return questions.slice();
  let end=n;
  while(end<questions.length && questions[end-1]?.group && questions[end]?.group===questions[end-1].group)end++;
  return questions.slice(0,end);
}
$("uploadForm").addEventListener("submit",async e=>{
  e.preventDefault();
  const file=$("pdf").files[0]; if(!file)return;
  $("uploadMsg").textContent="Reading file…";
  const fd=new FormData();fd.append("pdf",file);
  try{
    const r=await fetch("/upload",{method:"POST",body:fd});
    const j=await r.json();if(!r.ok)throw new Error(j.error||"Import failed");
    data=j;questions=j.questions;
    $("numQuestions").max=questions.length;$("numQuestions").value=Math.min(20,questions.length);
    $("settings").classList.remove("hidden");
    $("uploadMsg").innerHTML=`Imported <b>${questions.length}</b> MCQs. <b>${j.keyed_count}</b> have answer keys. <b>${j.grouped_count}</b> questions are attached to shared passage/data groups. Source order is preserved.`;
  }catch(err){$("uploadMsg").textContent="Error: "+err.message}
});
$("startBtn").onclick=()=>{
  const n=Math.min(Number($("numQuestions").value)||20,questions.length);
  order=groupAwareSlice(n);
  answers={};reviews=new Set();current=0;submitted=false;
  secondsLeft=(Number($("minutes").value)||20)*60;startedAt=Date.now();clearState();
  $("setup").classList.add("hidden");$("result").classList.add("hidden");$("test").classList.remove("hidden");
  $("testTitle").textContent=data.title;render();clearInterval(timerId);
  timerId=setInterval(()=>{secondsLeft--;$("timer").textContent=fmt(secondsLeft);saveState();if(secondsLeft<=0){clearInterval(timerId);submitTest(true)}},1000);
};
function render(){
  const q=order[current];$("progress").textContent=`  •  ${current+1}/${order.length}`;$("qmeta").textContent=`Question ${q.id}`;$("qtext").innerHTML="";
  if(q.context){const c=document.createElement("div");c.className="context";c.textContent=q.context;$("qtext").appendChild(c)}
  const stem=document.createElement("div");stem.textContent=q.question;$("qtext").appendChild(stem);$("options").innerHTML="";
  q.options.forEach(o=>{const label=document.createElement("label");label.className="option"+(answers[q.id]===o.key?" selected":"");label.innerHTML=`<input type="radio" name="opt" value="${o.key}" ${answers[q.id]===o.key?"checked":""}> <span><b>${o.key.toUpperCase()}.</b> ${escapeHtml(o.text)}</span>`;label.querySelector("input").onchange=()=>{answers[q.id]=o.key;saveState();render()};$("options").appendChild(label)});
  $("reviewBtn").textContent=reviews.has(q.id)?"🔖 Remove Review":"🔖 Mark for Review";$("prevBtn").disabled=current===0;$("nextBtn").disabled=current===order.length-1;$("timer").textContent=fmt(secondsLeft);renderPalette();saveState();
}
function renderPalette(){
  $("palette").innerHTML='<div class="palette-grid"></div><div class="legend"><span class="dot answered"></span> Answered &nbsp; <span class="dot review"></span> Review &nbsp; <span class="dot"></span> Unanswered</div>';
  const g=$("palette").querySelector(".palette-grid");order.forEach((q,i)=>{const b=document.createElement("button");b.className="pbtn";if(answers[q.id])b.classList.add("answered");if(reviews.has(q.id))b.classList.add("review");if(i===current)b.classList.add("current");b.textContent=i+1;b.onclick=()=>{current=i;render()};g.appendChild(b)});
}
$("prevBtn").onclick=()=>{if(current>0){current--;render()}};$("nextBtn").onclick=()=>{if(current<order.length-1){current++;render()}};
$("reviewBtn").onclick=()=>{const id=order[current].id;reviews.has(id)?reviews.delete(id):reviews.add(id);saveState();render()};$("submitBtn").onclick=()=>{if(confirm("Submit the test now?"))submitTest(false)};
function calculate(){const neg=Number($("negative").value)||0;let correct=0,wrong=0,unanswered=0,score=0,keyed=0;order.forEach(q=>{if(q.answer){keyed++;if(!answers[q.id])unanswered++;else if(answers[q.id]===q.answer){correct++;score+=1}else{wrong++;score-=neg}}else if(!answers[q.id])unanswered++});const attempted=order.filter(q=>answers[q.id]).length,scoredAttempted=order.filter(q=>q.answer&&answers[q.id]).length,accuracy=scoredAttempted?(correct/scoredAttempted)*100:0;return{correct,wrong,unanswered,score,keyed,attempted,scoredAttempted,accuracy,neg}}
function submitTest(auto){if(submitted)return;submitted=true;clearInterval(timerId);clearState();const r=calculate();$("test").classList.add("hidden");$("result").classList.remove("hidden");$("summary").innerHTML=[["Score",r.score.toFixed(2)],["Correct",r.correct],["Wrong",r.wrong],["Accuracy",r.accuracy.toFixed(1)+"%"],["Attempted",r.attempted],["Unattempted",r.unanswered],["Answer-keyed",r.keyed+"/"+order.length],["Time used",fmt(Number($("minutes").value)*60-secondsLeft)],["Mode",auto?"Auto-submitted":"Submitted"]].map(x=>`<div class="stat"><b>${x[1]}</b>${x[0]}</div>`).join("");renderReview()}
function renderReview(){$("reviewList").innerHTML=order.map((q,i)=>{const ua=answers[q.id],ca=q.answer;let cls=!ca?"unanswered":!ua?"unanswered":ua===ca?"correct":"wrong";const opts=q.options.map(o=>`<div>${o.key.toUpperCase()}. ${escapeHtml(o.text)}</div>`).join("");return `<div class="card review-item ${cls}"><h3>Question ${i+1} <span class="muted">(Q${q.id})</span></h3>${q.context?`<div class="context">${escapeHtml(q.context)}</div>`:""}<div class="review-question">${escapeHtml(q.question)}</div><div class="review-options">${opts}</div><div class="answerline">Your answer: <b>${ua?ua.toUpperCase():"Not attempted"}</b></div><div class="answerline">Correct answer: <b>${ca?ca.toUpperCase():"Not provided in file"}</b></div>${q.explanation?`<div class="explanation"><b>Explanation:</b><br>${escapeHtml(q.explanation).replace(/\n/g,"<br>")}</div>`:""}</div>`}).join("")}
function escapeHtml(s){return String(s).replace(/[&<>"']/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]))}
$("reviewAnswers").onclick=()=>renderReview();
$("downloadResult").onclick=()=>{const r=calculate();let out=`OFFLINE EXAM RESULT\n===================\nTest: ${data.title}\nDate: ${new Date().toLocaleString()}\nScore: ${r.score.toFixed(2)}\nCorrect: ${r.correct}\nWrong: ${r.wrong}\nAttempted: ${r.attempted}\nUnattempted: ${r.unanswered}\nAccuracy: ${r.accuracy.toFixed(1)}%\n\n`;order.forEach((q,i)=>{if(q.context)out+=`Common Passage/Data:\n${q.context}\n\n`;out+=`Question ${i+1} (Q${q.id})\n${q.question}\n`;q.options.forEach(o=>out+=`${o.key.toUpperCase()}. ${o.text}\n`);out+=`Your answer: ${answers[q.id]?answers[q.id].toUpperCase():"Not attempted"}\nCorrect answer: ${q.answer?q.answer.toUpperCase():"Not provided"}\n`;if(q.explanation)out+=`Explanation: ${q.explanation}\n`;out+="\n"});const blob=new Blob([out],{type:"text/plain;charset=utf-8"});const a=document.createElement("a");a.href=URL.createObjectURL(blob);a.download=(data.title||"exam")+"_result.txt";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)};
$("retakeBtn").onclick=()=>{$("result").classList.add("hidden");$("setup").classList.remove("hidden");$("reviewList").innerHTML=""};
