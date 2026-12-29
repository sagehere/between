<script setup lang="ts">
import {ref,reactive,onMounted,onBeforeUnmount,watch} from "vue"
import {get,post,put,errorMessage} from "../api"
import {store,toast} from "../store"
import {compress,photoUrl,safeHTML} from "../journal"

const props=defineProps<{entry:any}>()
const emit=defineEmits(["saved","cancel"])
const base="/api/spaces/"+store.spaceId
const draft=base+"/drafts/"+(props.entry?.id||0)
const title=ref(props.entry?.title||""),editor=ref<HTMLElement>(),ready=ref(false),busy=ref(false),status=ref("")
const meta=reactive<any>({photos:[],mood:"",weather:"",tags:"",date:"",favorite:false,...JSON.parse(JSON.stringify(props.entry?.extra||{}))})
const version=ref<string|null>(props.entry?.updated_at??null)
const saveCopy=ref(false)
const actions=["润色","续写","生成标题","总结"]
const prompt=ref(""),answer=ref(""),task=ref(""),failed=ref<File[]>([])
let selection:Range|null=null,timer:number,queue=Promise.resolve(),closed=false,dirty=false
function payload(){
 return {title:title.value,content:editor.value!.innerText,extra:{...meta,html:safeHTML(editor.value!.innerHTML,meta.photos,-1)},version:version.value}
}
function flush(){
 clearTimeout(timer)
 if(!dirty||closed||!editor.value)return
 const body=JSON.parse(JSON.stringify(payload()))
 dirty=false
 queue=queue.then(async()=>{
   try{await put(draft,body);status.value="草稿已保存"}
   catch(e){dirty=true;status.value="草稿保存失败，请手动保存"}
 })
}
function changed(){
 if(!ready.value)return
 dirty=true;status.value="正在编辑";clearTimeout(timer);timer=window.setTimeout(flush,650)
}
watch([title,meta],changed,{deep:true,flush:"sync"})
onBeforeUnmount(()=>{flush();closed=true})
onMounted(loadDraft)
async function loadDraft(){
 status.value=""
 try{
   const saved=await get(draft)
   if(closed)return
   let data=props.entry
   const stale=props.entry&&saved&&(!saved.version||saved.version!==props.entry.updated_at)
   if(saved&&confirm(stale?"草稿与当前日记版本不一致。恢复后只能另存为新日记，原文不变。要恢复吗？":"发现未完成的草稿，是否恢复？")){
     data=saved;title.value=saved.title;Object.assign(meta,saved.extra)
     version.value=saved.version??null
     saveCopy.value=!!stale
   }
   if(data?.extra?.html)editor.value!.innerHTML=safeHTML(data.extra.html,meta.photos,0,true)
   else editor.value!.innerText=data?.content||""
   ready.value=true
 }catch(e){status.value="草稿读取失败";toast(errorMessage(e),"error")}
}
function command(name:string,value=""){
 editor.value!.focus()
 document.execCommand(name,false,value)
 changed()
}
function remember(){
 const sel=window.getSelection()
 if(sel?.rangeCount&&editor.value?.contains(sel.getRangeAt(0).commonAncestorContainer))selection=sel.getRangeAt(0).cloneRange()
}
function restore(){
 editor.value!.focus()
 const sel=window.getSelection()
 if(selection&&editor.value!.contains(selection.commonAncestorContainer)){
   sel?.removeAllRanges();sel?.addRange(selection)
 }
}
function insert(id:number){
 restore();command("insertHTML",'<img data-photo="'+id+'" src="'+photoUrl(id)+'"><br>');remember()
}
function removePhoto(i:number){
 const [p]=meta.photos.splice(i,1)
 editor.value!.querySelectorAll('[data-photo="'+p.id+'"]').forEach(e=>e.remove())
}
const albumOpen=ref(false)
async function upload(files:File[]){
 busy.value=true
 for(const file of files){
  try{
   const photo=await post(base+"/photos",{data:await compress(file)})
   albumOpen.value=true
   meta.photos.push({...photo,caption:""})
   failed.value=failed.value.filter(f=>f!==file)
  }catch(e){if(!failed.value.includes(file))failed.value.push(file);toast(file.name+" 上传失败："+errorMessage(e),"error")}
 }
 busy.value=false
}
function choose(event:Event){
 const input=event.target as HTMLInputElement
 upload(Array.from(input.files||[]));input.value=""
}
function ask(action:string,all=false){
 remember()
 if(all||!selection||selection.collapsed){
   selection=document.createRange();selection.selectNodeContents(editor.value!)
   prompt.value=editor.value!.innerText
 }else prompt.value=selection.toString()
 if(!prompt.value.trim()){toast("请先输入文字","info");return}
 answer.value="";task.value=action
}
async function send(){
 busy.value=true
 try{answer.value=(await post(base+"/diary-writing",{action:task.value,text:prompt.value,confirmed:true})).text}
 catch(e){toast(errorMessage(e),"error")}finally{busy.value=false}
}
function apply(){
 if(task.value==="生成标题")title.value=answer.value.slice(0,100)
 else{
   const append=task.value==="续写"||task.value==="总结"
   if(append)selection?.collapse(false)
   task.value=""
   editor.value!.contentEditable="true"
   restore();command("insertText",(append?"\n":"")+answer.value)
 }
 task.value=""
}
async function finish(save:boolean){
 if(busy.value||!ready.value)return
 busy.value=true;flush();await queue
 try{
   let result
   if(save){
     const body=payload()
     result=props.entry&&!saveCopy.value?await put(base+"/diary/"+props.entry.id,body):await post(base+"/diary",body)
   }else if(!confirm("放弃这份草稿？"))return
   try{await put(draft,null)}catch{toast("草稿未能清除","error")}
   closed=true;clearTimeout(timer)
   if(save)emit("saved",result.id);else emit("cancel")
 }catch(e:any){
   if(save&&props.entry&&e.status===409)saveCopy.value=true
   toast(errorMessage(e),"error")
 }finally{busy.value=false}
}
</script>
<template>
<div class="card">
 <div class="row between wrap">
  <small role="status">{{status || "仅自己可见"}}</small>
  <div class="row" v-if="!task && ready">
   <button :disabled="busy" class="btn btn-ghost btn-sm" @click="finish(false)">取消</button>
   <button :disabled="busy" class="btn btn-primary btn-sm" @click="finish(true)">{{saveCopy?"另存为新日记":"保存日记"}}</button>
  </div>
 </div>
 <p v-if="saveCopy" role="status">草稿与当前日记版本不一致。另存会保留原日记。</p>
 <button v-if="!ready && status" class="btn btn-soft" @click="loadDraft">重新读取草稿</button>
 <fieldset class="writing" :disabled="busy||!!task||!ready">
  <input v-model="title" maxlength="100" placeholder="给这篇日记起个名字…" aria-label="标题">
  <details><summary>格式、段落与表情</summary>
   <div class="row wrap">
    <button type="button" v-for="(label,key) in {bold:'加粗',italic:'斜体',underline:'下划线',insertOrderedList:'编号',insertUnorderedList:'列表',insertHorizontalRule:'分割线',justifyLeft:'居左',justifyCenter:'居中',justifyRight:'居右',removeFormat:'清除格式'}" :key="key" @mousedown.prevent @click="command(key)">{{label}}</button>
    <button v-for="(label,key) in {h2:'标题',p:'正文',blockquote:'引用'}" :key="key" @mousedown.prevent @click="command('formatBlock',key)">{{label}}</button>
    <label>文字<input type="color" value="#f5ce86" @change="restore();command('foreColor',($event.target as HTMLInputElement).value)"></label>
    <label>高亮<input type="color" value="#614782" @change="restore();command('hiliteColor',($event.target as HTMLInputElement).value)"></label>
   </div>
   <button v-for="emoji in ['🙂','💜','🌿']" :key="emoji" @mousedown.prevent @click="command('insertText',emoji)">{{emoji}}</button>
  </details>
  <div class="row wrap">
   <label class="btn btn-soft btn-sm">＋ 照片<input class="photo-picker" type="file" multiple accept="image/*" @change="choose"></label>
   <button @mousedown.prevent @click="command('undo')">撤销</button><button @mousedown.prevent @click="command('redo')">恢复</button>
  </div>
  <div ref="editor" class="story composer" aria-label="日记正文" role="textbox" aria-multiline="true" :contenteditable="ready&&!busy&&!task" @input="changed" @keyup="remember" @mouseup="remember" @blur="remember" @paste.prevent="command('insertText',$event.clipboardData?.getData('text/plain'))" @drop.prevent></div>
  <details><summary>✦ AI 写作 · 每次发送前确认</summary><div class="row wrap"><button v-for="a in actions" :key="a" @mousedown.prevent @click="ask(a)">{{a}}</button></div></details>
  <details v-if="meta.photos.length" :open="albumOpen" @toggle="albumOpen=($event.target as HTMLDetailsElement).open">
   <summary>照片管理 <small>{{meta.photos.length}} 张 · 插图、说明与排序</small></summary>
   <p class="small">未插入正文的照片将展示在文末相册。</p>
  <div v-for="(p,i) in (meta.photos as any[])" :key="p.id" class="row wrap">
   <img width="70" :src="photoUrl(p.id)" alt="照片">
   <input style="flex:1;min-width:100px" v-model="p.caption" maxlength="300" placeholder="图片说明">
   <button @click="insert(p.id)">插入正文</button>
   <button :disabled="!i" aria-label="上移" @click="meta.photos.splice(i-1,0,meta.photos.splice(i,1)[0])">↑</button>
   <button :disabled="i===meta.photos.length-1" aria-label="下移" @click="meta.photos.splice(i+1,0,meta.photos.splice(i,1)[0])">↓</button>
   <button @click="removePhoto(i)">移除</button>
  </div>
  </details>
  <button v-for="file in failed" :key="file.name" @click="upload([file])">重试 {{file.name}}</button>
  <details><summary>心情、天气、日期、标签与收藏</summary>
   <div class="writing"><input v-model="meta.mood" placeholder="心情" maxlength="80"><input v-model="meta.weather" placeholder="天气" maxlength="80"><input type="date" v-model="meta.date" aria-label="日期"><input v-model="meta.tags" maxlength="300" placeholder="标签，用逗号分隔"></div>
   <label><input type="checkbox" v-model="meta.favorite"> 收藏日记</label>
  </details>
 </fieldset>
 <div v-if="task" class="writing">
  <b>{{task}} · {{answer?'预览结果':'将发送以下文字至 AI 服务商，发送后无法收回'}}</b>
  <small v-if="answer && task==='润色'">采用后将用纯文字替换所选内容，选区内的插图仍保留在相册。</small>
  <textarea v-if="answer" v-model="answer" rows="6"/><textarea v-else v-model="prompt" rows="6"/>
  <div class="row wrap">
   <button v-if="answer" class="btn btn-primary" @click="apply">采用</button>
   <template v-else><button :disabled="busy" @click="ask(task,true)">使用整篇正文</button><button class="btn btn-primary" :disabled="busy||!prompt.trim()" @click="send">确认发送</button></template>
   <button :disabled="busy" @click="task=''">放弃</button>
  </div>
 </div>
</div>
</template>
<style scoped>
.writing{display:grid;gap:12px;border:0;margin:10px 0;padding:0;min-width:0;grid-template-columns:minmax(0,1fr)}
.composer{min-height:240px;padding:14px;border:1px solid var(--line);border-radius:12px;line-height:1.9}
.writing button:not(.btn){color: var(--gold);padding:7px}
.photo-picker{position:absolute;width:1px;height:1px;opacity:0}
label:focus-within{outline:2px solid var(--violet)}
</style>
