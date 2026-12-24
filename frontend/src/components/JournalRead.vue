<script setup lang="ts">
import {computed} from "vue"
import {safeHTML,photoUrl} from "../journal"
const props=defineProps<{extra:any,text:string,share?:number}>()
const images=computed(()=>props.extra?.photos||[])
const html=computed(()=>safeHTML(props.extra?.html||"",images.value,props.share))
const album=computed(()=>images.value.filter(p=>!html.value.includes('data-photo="'+p.id+'"')))
</script>
<template>
<div class="story">
 <template v-if="html"><b v-if="extra.title">{{extra.title}}</b><div v-html="html"></div></template>
 <div v-else>{{text}}</div>
 <div v-if="album.length" class="album">
  <figure v-for="p in album" :key="p.id"><img loading="lazy" :src="photoUrl(p.id,share)" :alt="p.caption||'日记照片'"><figcaption>{{p.caption}}</figcaption></figure>
 </div>
 <small>{{[extra?.date,extra?.mood,extra?.weather,extra?.tags,extra?.favorite?'★ 收藏':''].filter(Boolean).join(' · ')}}</small>
</div>
</template>
