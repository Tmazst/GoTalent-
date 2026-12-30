"use strict";
document.addEventListener("DOMContentLoaded", () => {
  const err = document.querySelector(".form-error");
  if (err) {err.focus(); err.scrollIntoView({block:"center"});}
  document.querySelectorAll("[data-upload-form]").forEach(form => {
    const status=form.querySelector(".upload-status"); let working=0;
    const setBusy=()=>form.querySelectorAll("[data-submit]").forEach(b=>b.disabled=working>0);
    form.querySelectorAll('input[type="file"]').forEach(input=>{
      const feedback=document.createElement("div");feedback.className="file-feedback";feedback.setAttribute("aria-live","polite");input.after(feedback);
      input.addEventListener("change",async()=>{
        const files=Array.from(input.files);if(!files.length){feedback.textContent="";return;}
        working++;setBusy();feedback.classList.remove("file-error");feedback.textContent="Preparing selected images…";
        try{
          if(files.length>3)throw new Error("Choose no more than three images.");
          const output=[];
          for(const file of files){
            if(!["image/jpeg","image/png"].includes(file.type))throw new Error("Choose a JPEG or PNG image.");
            if(file.size>20*1024*1024)throw new Error("Choose an image smaller than 20 MB to prepare on this device.");
            if(typeof createImageBitmap!=="function"||typeof DataTransfer!=="function"){if(file.size>2*1024*1024)throw new Error("This browser cannot resize files. Choose images smaller than 2 MB.");output.push(file);continue;}
            const bitmap=await createImageBitmap(file);try{
              if(Math.min(bitmap.width,bitmap.height)<100)throw new Error("Choose an image at least 100 pixels per side.");
              const scale=Math.min(1,1800/Math.max(bitmap.width,bitmap.height));
              const canvas=document.createElement("canvas");canvas.width=Math.round(bitmap.width*scale);canvas.height=Math.round(bitmap.height*scale);
              const ctx=canvas.getContext("2d");ctx.fillStyle="#fff";ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);
              let blob=await new Promise(resolve=>canvas.toBlob(resolve,"image/jpeg",.83));
              if(!blob||blob.size>2*1024*1024)throw new Error("Image is still too large. Choose a smaller image.");
              output.push(new File([blob],"sample.jpg",{type:"image/jpeg"}));
            }finally{bitmap.close();}
          }
          if(typeof DataTransfer==="function"){const dt=new DataTransfer();output.forEach(file=>dt.items.add(file));input.files=dt.files;}
          feedback.textContent=output.length+" image(s) ready · "+Math.round(output.reduce((sum,f)=>sum+f.size,0)/1024)+" KB. Not uploaded yet.";
        }catch(e){input.value="";feedback.textContent=e.message||"Unable to prepare image. Choose a smaller JPEG or PNG.";feedback.classList.add("file-error");}
        finally{working--;setBusy();}
      });
    });
    let submitting=false;
    form.addEventListener("submit",e=>{if(working||submitting){e.preventDefault();return;}submitting=true;if(status)status.textContent="Sending to GoTalent… Please wait for confirmation.";form.classList.add("sending");});
  });
  const kyc=document.querySelector("[data-kyc-form]");
  if(kyc){const dob=kyc.elements.date_of_birth,guardian=kyc.querySelector("[data-guardian]");const sync=()=>{const v=dob.value;if(!v){guardian.hidden=false;return;}const now=new Date(),b=new Date(v+"T00:00:00");let age=now.getFullYear()-b.getFullYear();if(now.getMonth()<b.getMonth()||(now.getMonth()===b.getMonth()&&now.getDate()<b.getDate()))age--;guardian.hidden=age>=18;["guardian_name","guardian_relationship","guardian_consent"].forEach(n=>kyc.elements[n].required=age>=16&&age<18);};dob.addEventListener("change",sync);sync();}
  const project=document.querySelector("[data-project-form]");
  if(project){const rows=project.querySelector("[data-budget-rows]"),total=project.querySelector("[data-budget-total]");
    const update=()=>{let cents=0;rows.querySelectorAll('[name="budget_amount"]').forEach(i=>cents+=Math.round((Number(i.value)||0)*100));const target=Math.round((Number(project.elements.funding_target.value)||0)*100);total.textContent="Budget total: E"+(cents/100).toFixed(2)+" · "+(cents===target&&target>0?"Matches target":"Difference E"+((target-cents)/100).toFixed(2));total.classList.toggle("balanced",cents===target&&target>0);};
    project.querySelector("[data-add-budget]").addEventListener("click",()=>{if(rows.children.length>=8)return;const row=rows.firstElementChild.cloneNode(true);row.querySelectorAll("input").forEach(i=>i.value="");rows.append(row);update();});
    rows.addEventListener("click",e=>{if(e.target.matches("[data-remove-budget]")){if(rows.children.length>1)e.target.closest(".budget-row").remove();else e.target.closest(".budget-row").querySelectorAll("input").forEach(i=>i.value="");update();}});
    project.addEventListener("input",update);update();}
});

document.addEventListener("DOMContentLoaded", () => {
  const form=document.querySelector("[data-payment-status]");
  if (!form) return;
  const message=form.querySelector("[data-payment-message]");
  let attempts=0;
  async function check() {
    try {
      const result=await fetch(form.action,{method:"POST",body:new FormData(form),headers:{"Accept":"application/json"},credentials:"same-origin",cache:"no-store"});
      if (!result.ok) throw new Error("Status unavailable");
      const data=await result.json();
      if (data.status!=="pending") {location.reload();return;}
      if (++attempts<8) setTimeout(check,15000);
      else message.textContent="Still pending. Use Check payment status or return to this receipt later.";
    } catch {message.textContent="Automatic check paused. Use Check payment status to try again.";}
  }
  setTimeout(check,10000);
});
