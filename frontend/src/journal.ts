import {store} from "./store"
export function photoUrl(id:number,share=0){
 return "/api/spaces/"+store.spaceId+"/photos/"+id+"?share="+share
}

// Rebuild from a closed set of elements before inserting stored or pasted content.
export function safeHTML(source:string, photos:any[], share=0, editing=false){
 const tpl=document.createElement("template")
 tpl.innerHTML=source
 for(const el of Array.from(tpl.content.querySelectorAll("*")) as HTMLElement[]){
   if(el.namespaceURI!=="http://www.w3.org/1999/xhtml" || !/^(DIV|SPAN|BR|P|B|STRONG|I|EM|U|H2|H3|BLOCKQUOTE|UL|OL|LI|HR|FONT|IMG)$/.test(el.tagName)){
     el.replaceWith(...el.childNodes);continue
   }
   const id=Number(el.dataset.photo)
   const {color,backgroundColor,textAlign,fontWeight,fontStyle,textDecorationLine}=el.style
   const font=el.getAttribute("color")
   for(const attr of Array.from(el.attributes))el.removeAttribute(attr.name)
   if(el.tagName==="IMG"){
     const p=photos.find(p=>p.id===id)
     if(!p){el.remove();continue}
     el.dataset.photo=String(id)
     el.setAttribute("alt",editing?"照片":p.caption||"照片")
     if(editing||share>=0)el.setAttribute("src",photoUrl(id,share))
     if(!editing&&share>=0&&p.caption){
       const label=document.createElement("small")
       label.textContent=p.caption;el.after(label)
     }
   }else{
     Object.assign(el.style,{color:color||font||"",backgroundColor,textAlign,fontWeight,fontStyle,textDecorationLine})
   }
 }
 return tpl.innerHTML
}
export async function compress(file:File){
 const bitmap=await createImageBitmap(file)
 const scale=Math.min(1,2048/Math.max(bitmap.width,bitmap.height))
 const canvas=document.createElement("canvas")
 canvas.width=Math.max(1,Math.round(bitmap.width*scale))
 canvas.height=Math.max(1,Math.round(bitmap.height*scale))
 const ctx=canvas.getContext("2d")!
 ctx.fillStyle="white";ctx.fillRect(0,0,canvas.width,canvas.height)
 ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);bitmap.close()
 for(const quality of [.92,.84,.75,.65]){
   const data=canvas.toDataURL("image/jpeg",quality).split(",")[1]
   if(data.length<=2000000)return data
 }
 throw Error("照片过大，请裁剪后重试")
}
