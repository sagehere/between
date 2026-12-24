<script setup lang="ts">
import { ref, onMounted, watch } from "vue";
import { useRoute } from "vue-router";
import { get, post, errorMessage } from "../api";
import { toast } from "../store";

const data=ref<any>({items:[],members:[]}), edit=ref<any>(null), busy=ref(false);
const mode=ref("手动输入"), notes=ref(""), options=ref<any>({}), selected=ref<string[]>([]);
const route=useRoute();
async function load(){
  try { data.value=await get("/api/moments") } catch(e){ toast(errorMessage(e),"error") }
}
function open(item?:any){
  const today=new Date();
  edit.value=item?JSON.parse(JSON.stringify(item)):{
    title:"",day: new Date(today.getTime()-today.getTimezoneOffset()*60000).toISOString().slice(0,10),
    content:"",viewers:[],editors:[],scope:"private",sources:[],owner:data.value.me
  };
  notes.value=""; mode.value="手动输入"; selected.value=[]; options.value={};
}
onMounted(async()=>{await load();if(route.query.new)open()});
watch(()=>[mode.value,edit.value?.scope,edit.value?.viewers.join()],async(_,__,cleanup)=>{
  let stale=false; cleanup(()=>stale=true);
  selected.value=[]; options.value={};
  if(!edit.value || mode.value==="手动输入")return;
  try{const items=await post("/api/moments/sources",edit.value);if(!stale)options.value=items}
  catch(e){if(!stale)toast(errorMessage(e),"error")}
})
async function submit(generate=false){
  if(busy.value)return;
  busy.value=true;
  try{
    if(generate){
      const result=await post("/api/moments/generate",{moment:edit.value,mode:mode.value,notes:notes.value,selected:selected.value});
      Object.assign(edit.value,result);
      toast("已生成草稿，请核对日期和内容再保存","success")
    }else{
      await post("/api/moments",edit.value);edit.value=null;await load();toast("里程碑已保存","success");window.scrollTo(0,0)
    }
  }catch(e){toast(errorMessage(e),"error")}finally{busy.value=false}
}
function audienceChanged(){
  edit.value.editors=edit.value.editors.filter(id=>edit.value.scope==="space"||edit.value.scope==="selected"&&edit.value.viewers.includes(id));
  if(edit.value.scope!=="selected")edit.value.viewers=[];
}
</script>
<template>
<section class="card mb-16">
  <div class="row between wrap"><h2 class="section-title">纪念时刻</h2><button v-if="!edit" class="btn btn-primary" @click="open()">＋ 记里程碑</button></div>
  <fieldset v-if="edit" :disabled="busy" class="moment">
    <label>纪念日期<input v-model="edit.day" type="date"></label>
    <template v-if="edit.owner===data.me">
      <label>可见范围<select v-model="edit.scope" @change="audienceChanged"><option value="private">仅自己</option><option value="selected">指定成员</option><option value="space">整个空间</option></select></label>
      <div v-if="edit.scope!=='private'">
        <div v-for="m in data.members.filter(m=>m.id!==data.me && (!edit.created || m.joined<=edit.created))" :key="m.id" class="row wrap">
          {{m.name}}
          <label v-if="edit.scope==='selected'"><input type="checkbox" v-model="edit.viewers" :value="m.id" @change="audienceChanged"> 可见</label>
          <label v-if="edit.scope==='space'||edit.viewers.includes(m.id)"><input type="checkbox" v-model="edit.editors" :value="m.id"> 共同编辑</label>
        </div>
        <button class="link" @click="edit.editors=[];edit.viewers=[]">清空成员授权</button>
      </div>
    </template>
    <details><summary>✦ AI 起草</summary>
      <select v-model="mode" aria-label="生成方式"><option>手动输入</option><option>自选素材</option><option>智能推荐</option></select>
      <textarea v-if="mode==='手动输入'" v-model="notes" placeholder="输入本次发送给 AI 的经历" maxlength="4000"/>
      <template v-else>
        <p v-if="!Object.keys(options).length">暂无共同授权素材，可在「我的」中查看 AI 授权。</p>
        <label v-for="(label,key) of options" :key="key" class="row"><input v-if="mode==='自选素材'" v-model="selected" type="checkbox" :value="key">{{label}}</label>
        <p v-if="mode==='智能推荐'">将使用以上全部授权素材推荐一个时刻。</p>
      </template>
      <button class="btn btn-soft" @click="submit(true)">生成并填入草稿</button>
    </details>
    <label>标题<input v-model="edit.title" maxlength="100"></label>
    <label>纪念文案<textarea v-model="edit.content" rows="5" maxlength="10000"/></label>
    <button v-if="edit.sources.length && edit.owner===data.me" class="link" @click="edit.sources=[];edit.title='';edit.content=''">清空引用和文案，重新撰写</button>
    <div class="row"><button class="btn btn-primary" @click="submit()">保存里程碑</button><button class="btn btn-ghost" @click="edit=null">取消</button></div>
  </fieldset>
  <article v-else v-for="m in data.items" :key="m.id" class="moment">
    <div class="row between"><small>{{m.day}} · {{m.scope==='private'?'仅自己':m.scope==='space'?'整个空间':'指定成员'}}</small><button v-if="m.editable" class="link" @click="open(m)">编辑</button></div>
    <h3>{{m.title}}</h3>
    <details v-if="m.content && m.content.length > 120">
      <summary>查看全文</summary>
      <p>{{ m.content }}</p>
    </details>
    <p v-else-if="m.content">{{ m.content }}</p>
  </article>
</section>
</template>
<style scoped>.moment{display:grid;gap:10px;min-width:0;margin-top:16px;border:none;border-top:1px solid var(--line);padding:14px 0 0;overflow-wrap:anywhere}
.moment h3,.moment p{margin:0;white-space:pre-wrap}
</style>
