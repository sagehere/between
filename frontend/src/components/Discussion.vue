<script setup lang="ts">
import { ref, nextTick } from "vue"
import {get,post,put,del,errorMessage} from "../api"
import {toast,store} from "../store"
const props=defineProps<{item:any;focus?:number}>()
const base="/api/spaces/"+store.spaceId+"/snapshots/"+props.item.snapshot_id
const thread=ref<any>(), reply=ref<any>(), text=ref(""), busy=ref(false)
async function change(action?:()=>Promise<any>){
 if(busy.value)return
 busy.value=true
 try{
   if(action)await action()
   thread.value=await get(base+"/comments")
   if(props.focus && !action){
     await nextTick()
     const target=document.getElementById("comment-"+props.focus)
     if(target) target.scrollIntoView({block:"center"})
     else toast("评论已删除或无法查看","error")
   }
   if(action){text.value="";reply.value=null}
 }catch(e){toast(errorMessage(e),"error")}finally{busy.value=false}
}
</script>
<template>
<details :open="!!focus" @toggle="($event.target as HTMLDetailsElement).open && change()">
 <summary>评论与回复</summary>
 <template v-if="thread">
  <button v-if="item.can_revoke" class="link" :disabled="busy" @click="change(()=>put(base+'/discussion?enabled='+!thread.enabled))">{{thread.enabled?'关闭':'开启'}}评论</button>
  <div v-for="m in thread.items" :key="m.id" :id="'comment-'+m.id" :class="{target:m.id===focus}" class="message">
   <b>{{m.name}}</b> <small v-if="m.parent">回复 {{thread.items.find(p=>p.id===m.parent)?.name}}</small>
   <p>{{m.text}}</p>
   <button v-if="thread.enabled" class="link" @click="reply=m">回复</button>
   <button v-if="m.removable" class="link" @click="change(()=>del(base+'/comments/'+m.id))">删除</button>
  </div>
  <form v-if="thread.enabled" @submit.prevent="change(()=>post(base+'/comments',{text,parent:reply?.id}))">
   <button v-if="reply" type="button" class="link" @click="reply=null">回复 {{reply.name}} ×</button>
   <input aria-label="评论" v-model="text" maxlength="2000" placeholder="写下评论…" required>
   <button class="btn btn-soft btn-sm" :disabled="busy||!text.trim()">发送</button>
  </form>
  <small v-else>评论已关闭</small>
 </template>
</details>
</template>
<style scoped>.target{box-shadow:inset 3px 0 var(--gold);padding-left:12px!important}.message{padding:10px 0;border-top:1px solid var(--line);overflow-wrap:anywhere;white-space:pre-wrap}.link{margin:5px 12px 5px 0}details{margin:12px 0}form{display:flex;gap:6px;flex-wrap:wrap}input{flex:1;min-width:100px}</style>
