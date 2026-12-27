<script setup lang="ts">
import { reactive, ref, watch } from "vue";
import { errorMessage, post, put } from "../api";
import { toast } from "../store";

const props = defineProps<{ config: { mode: string; configured: boolean; model: string; base_url: string; timeout: number; max_tokens: number; has_key: boolean } }>();
const emit = defineEmits(["saved"]);
const busy = ref(false);
const form = reactive({ mode: "", ai_base_url: "", ai_model: "", ai_api_key: "", ai_timeout: 25, ai_max_tokens: 0 });
watch(() => props.config, c => {
  Object.assign(form, { mode: c.mode, ai_base_url: c.base_url, ai_model: c.model, ai_api_key: "",
    ai_timeout: c.timeout, ai_max_tokens: c.max_tokens });
}, { immediate: true });

async function submit(test = false) {
  if (!test && props.config.mode === "admin" && props.config.has_key &&
      (form.mode !== "admin" || !form.ai_api_key) && !confirm("保存将清除后台已存密钥，确定继续？")) return;
  busy.value = true;
  try {
    if (test) {
      await post("/api/admin/ai-config/test");
      toast("AI 连接测试成功", "success");
    } else {
      await put("/api/admin/ai-config", form.mode === "admin" ? form : { mode: form.mode });
      form.ai_api_key = "";
      emit("saved");
      toast("AI 服务配置已保存", "success");
    }
  } catch (e) {
    toast(errorMessage(e), "error");
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <form class="card ai-config" @submit.prevent="submit()">
    <div class="section-head"><h2>AI 服务</h2><span class="tag">{{ config.configured ? config.model : config.mode === "off" ? "已停用" : "未配置" }}</span></div>
    <label>配置来源
      <select v-model="form.mode" @change="form.ai_api_key = ''">
        <option value="env">服务器环境变量</option>
        <option value="admin">管理后台</option>
        <option value="off">停用</option>
      </select>
    </label>
    <template v-if="form.mode === 'admin'">
      <label>OpenAI 兼容接口地址<input v-model.trim="form.ai_base_url" @input="form.ai_api_key = ''" type="url" placeholder="https://example.com/v1" required /></label>
      <label>API Key（可选）<input v-model.trim="form.ai_api_key" autocomplete="new-password" type="password" placeholder="留空表示不使用密钥" /></label>
      <p class="small muted">密钥加密保存，不会回显。每次保存请重新填写所需密钥。更换地址会清空输入的密钥。</p>
      <label>模型 ID<input v-model.trim="form.ai_model" maxlength="200" required /></label>
      <label>超时（秒）<input v-model.number="form.ai_timeout" type="number" min="0.1" max="600" step="0.1" required /></label>
      <label>最大输出 Token（0 表示沿用各功能上限）<input v-model.number="form.ai_max_tokens" type="number" min="0" required /></label>
    </template>
    <p v-else class="small muted">{{ form.mode === "off" ? "停用后不会自动回退到环境变量。" : "沿用服务器设置。切换到此模式会清除后台配置。" }}</p>
    <div class="row wrap">
      <button class="btn btn-primary btn-sm" :disabled="busy">保存配置</button>
      <button type="button" class="btn btn-ghost btn-sm" :disabled="busy || !config.configured" @click="submit(true)">测试已保存的配置</button>
    </div>
  </form>
</template>

<style scoped>
.ai-config { display:grid; gap:14px; max-width:640px }
.ai-config label { display:grid; gap:6px; min-width:0 }
</style>
