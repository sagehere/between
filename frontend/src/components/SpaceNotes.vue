<script setup lang="ts">
import { onMounted, ref } from "vue";
import { del, errorMessage, get, post, put } from "../api";
import { formatDateTimeShort } from "../utils";
import { toast } from "../store";

const props = defineProps<{ kind: "lesson" | "topic"; target: string }>();
const path = "/api/notes/" + props.kind + "/" + encodeURIComponent(props.target);
type Note = { id: number; author: string; mine: boolean; created: string; text: string };
const notes = ref<Note[]>([]);
const editing = ref<number | null>(null);
const draft = ref("");
const busy = ref(false);
const error = ref("");

async function load() {
  error.value = "";
  try {
    notes.value = (await get(path)).items;
  } catch (e) {
    error.value = errorMessage(e);
  }
}
onMounted(load);

function edit(note?: Note) {
  editing.value = note?.id ?? null;
  draft.value = note?.text ?? "";
}

async function save(remove?: number) {
  if (busy.value || (remove && !confirm("删除这条空间笔记？其他成员也将无法查看。"))) return;
  busy.value = true;
  try {
    if (remove) {
      await del(path + "/" + remove);
      if (editing.value === remove) edit();
    } else {
      const body = { text: draft.value.trim() };
      if (editing.value) await put(path + "/" + editing.value, body);
      else await post(path, body);
      edit();
    }
    await load();
  } catch (e) {
    toast(errorMessage(e), "error");
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section class="card mt-16">
    <h3>空间笔记</h3>
    <p class="small muted">发布时已加入本空间的成员可见。仅作者可编辑或删除单条笔记。</p>
    <form class="mt-12" @submit.prevent="save()">
      <textarea v-model="draft" aria-label="空间笔记正文" :disabled="busy" maxlength="5000" placeholder="写下想和空间成员分享的想法…" />
      <div class="row mt-8">
        <button class="btn btn-primary btn-sm" :disabled="busy || !draft.trim()">{{ editing ? "保存修改" : "发布笔记" }}</button>
        <button v-if="editing" type="button" class="btn btn-ghost btn-sm" :disabled="busy" @click="edit()">取消编辑</button>
      </div>
    </form>
    <p v-if="error" role="alert">{{ error }} <button class="link" @click="load">重试</button></p>
    <article v-for="note in notes" :key="note.id" class="mt-16">
      <div class="row wrap small muted">
        <strong>{{ note.author }}</strong>{{ formatDateTimeShort(note.created) }}
        <template v-if="note.mine">
          <button class="link" :disabled="busy || !!draft" @click="edit(note)">编辑</button>
          <button class="link" :disabled="busy" @click="save(note.id)">删除</button>
        </template>
      </div>
      <p class="mt-4">{{ note.text }}</p>
    </article>
  </section>
</template>

<style scoped>
article { border-top:1px solid var(--line); padding-top:12px; overflow-wrap:anywhere }
article p { white-space:pre-wrap }
</style>
