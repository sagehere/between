<script setup lang="ts">
import { onMounted, reactive, ref, watch } from "vue";
import { del, errorMessage, get, post, put } from "../api";
import { toast } from "../store";

const props = defineProps<{ config: { mode: string; configured: boolean; model: string; base_url: string; timeout: number; context_window: number; stats: Record<string,number>; max_tokens: number; has_key: boolean } }>();
const emit = defineEmits(["saved"]);
const busy = ref(false);
const limits = ref<Record<string,{window:number;output:number}>>({});
function selectModel(event: Event) {
  form.ai_model = (event.target as HTMLSelectElement).value;
  const info = limits.value[form.ai_model];
  if (info) {
    form.ai_context_window = info.window;
    form.ai_max_tokens = info.output;
    toast("已根据接口信息填入模型预算，请核对后保存", "info");
  }
}
const models = ref<string[]>([]);
const fetching = ref(false);
const form = reactive({ reuse_key: false, mode: "", ai_base_url: "", ai_model: "", ai_api_key: "", ai_timeout: props.config.timeout, ai_context_window: 128000, ai_max_tokens: 0 });
watch(() => props.config, c => {
  Object.assign(form, { reuse_key: c.mode === "admin" && c.has_key, mode: c.mode, ai_base_url: c.base_url, ai_model: c.model, ai_api_key: "",
    ai_timeout: c.timeout, ai_context_window: c.context_window, ai_max_tokens: c.max_tokens });
}, { immediate: true });

watch(() => [form.mode, form.ai_base_url, form.ai_api_key, form.reuse_key], () => {
  models.value = [];
});

async function fetchModels() {
  fetching.value = true;
  models.value = [];
  try {
    const { mode, ai_base_url, ai_api_key, ai_timeout, reuse_key } = form;
    const data = await post("/api/admin/ai-config/models", { mode, ai_base_url, ai_api_key, ai_timeout, reuse_key });
    limits.value = data.limits || {};
    models.value = data.models;
    if (!models.value.length) toast("接口没有返回可用模型，可手动填写模型 ID", "info");
  } catch (e) {
    toast(errorMessage(e), "error");
  } finally {
    fetching.value = false;
  }
}

async function submit(test = false) {
  if (fetching.value || busy.value) return;
  if (!test && props.config.mode === "admin" && props.config.has_key &&
      (form.mode !== "admin" || (!form.ai_api_key && !form.reuse_key)) && !confirm("保存将清除后台已存密钥，确定继续？")) return;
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
interface Quota {
  id: number;
  username: string;
  display_name: string;
  daily_limit: number;
  used: number;
  is_custom: boolean;
  draft?: number | "";
}

const quotas = ref<Quota[]>([]);
const defaultLimit = ref(10);
const defaultDraft = ref(10);
const quotaBusy = ref(false);
const timezone = ref("");
onMounted(async () => {
  try {
    const data = await get("/api/admin/ai-quotas");
    defaultDraft.value = defaultLimit.value = data.default_limit;
    quotas.value = data.users;
    timezone.value = data.timezone;
  } catch (e) {
    toast(errorMessage(e), "error");
  }
});

async function saveQuota(user?: Quota, reset = false) {
  if (quotaBusy.value) return;
  quotaBusy.value = true;
  try {
    if (user) {
      const url = `/api/admin/ai-quotas/${user.id}`;
      const data = reset ? await del(url) : await put(url, { daily_limit: user.draft ?? user.daily_limit });
      Object.assign(user, data, { draft: undefined });
    } else {
      const data = await put("/api/admin/ai-quotas/default", { daily_limit: defaultDraft.value });
      defaultLimit.value = data.default_limit;
      for (const row of quotas.value) {
        if (!row.is_custom) row.daily_limit = defaultLimit.value;
      }
    }
    toast(reset ? "已恢复默认额度" : "每日额度已保存", "success");
  } catch (e) {
    toast(errorMessage(e), "error");
  } finally {
    quotaBusy.value = false;
  }
}
</script>

<template>
  <form class="card ai-config" @submit.prevent="submit()">
    <div class="section-head"><h2>AI 服务</h2><span class="tag">{{ config.configured ? config.model : config.mode === "off" ? "已停用" : "未配置" }}</span></div>
    <div v-if="config.stats?.requests" class="card-soft small muted">
      <strong>本进程启动以来 · {{ config.stats.requests }} 次调用</strong>
      <p>成功率 {{ Math.round(100*(config.stats.success || 0)/config.stats.requests) }}% · 平均 {{ Math.round(config.stats.duration_ms/config.stats.requests) }} ms · 截断 {{ config.stats.truncated || 0 }} 次 · 重试 {{ config.stats.retries || 0 }} 次</p>
      <p v-if="config.stats.measured">上游已报告 {{ config.stats.measured }} 次 · 输入 {{ config.stats.input_tokens }} / 输出 {{ config.stats.output_tokens }} Token · 平均窗口使用 {{ (100*config.stats.utilization/config.stats.measured).toFixed(1) }}%</p>
      <p v-if="config.stats.batches">完整生成 {{ config.stats.complete_batches || 0 }} / {{ config.stats.batches }} 批</p>
    </div>
    <label>配置来源
      <select v-model="form.mode" :disabled="fetching || busy" @change="form.ai_api_key = ''; form.reuse_key = false">
        <option value="env">服务器环境变量</option>
        <option value="admin">管理后台</option>
        <option value="off">停用</option>
      </select>
    </label>
    <template v-if="form.mode === 'admin'">
      <label>OpenAI 兼容接口地址<input v-model.trim="form.ai_base_url" :disabled="fetching || busy" @input="form.ai_api_key = ''; form.reuse_key = false" type="url" placeholder="https://example.com/v1" required /></label>
      <label v-if="config.mode === 'admin' && config.has_key && form.ai_base_url === config.base_url" class="key-choice">
        <input v-model="form.reuse_key" type="checkbox" :disabled="fetching || busy" @change="form.ai_api_key = ''" /> 使用已保存的密钥
      </label>
      <label v-if="!form.reuse_key">API Key（可选）<input v-model.trim="form.ai_api_key" :disabled="fetching || busy" autocomplete="new-password" type="password" placeholder="留空表示不使用密钥" /></label>
      <p class="small muted">密钥加密保存，不会回显。更换地址会清空输入的密钥。</p>
      <div class="row wrap">
        <button type="button" class="btn btn-soft btn-sm" :disabled="busy || fetching || !form.ai_base_url" @click="fetchModels">
          {{ fetching ? "正在拉取…" : "拉取模型列表" }}
        </button>
        <span class="small muted" role="status">{{ models.length ? "已获取 " + models.length + " 个模型" : "也可手动填写模型 ID" }}</span>
      </div>
      <label v-if="models.length">可用模型
        <select :value="models.includes(form.ai_model) ? form.ai_model : ''" @change="selectModel">
          <option disabled value="">选择模型以填入下方 ID</option>
          <option v-for="id in models" :key="id" :value="id">{{ id }}</option>
        </select>
      </label>
      <label>模型 ID<input v-model.trim="form.ai_model" maxlength="200" required /></label>
      <label>超时（秒）<input v-model.number="form.ai_timeout" type="number" min="0.1" max="600" step="0.1" required /></label>
      <label>上下文窗口（Token，预留 10% 余量）
        <input v-model.number="form.ai_context_window" type="number" list="windows" min="1024" max="10000000" required />
        <datalist id="windows"><option v-for="n in [32000,64000,128000,200000,256000,512000,1000000]" :value="n" :key="n" /></datalist>
      </label>
      <p class="small muted">选择模型时如接口提供窗口信息会自动填入。请核对实际模型和网关限制，尤其是手动切换模型后。</p>
      <label>最大输出 Token（0 按任务分配，最高 32768）<input v-model.number="form.ai_max_tokens" type="number" min="0" required /></label>
    </template>
    <p v-else class="small muted">{{ form.mode === "off" ? "停用后不会自动回退到环境变量。" : "沿用服务器设置。切换到此模式会清除后台配置。" }}</p>
    <div class="row wrap">
      <button class="btn btn-primary btn-sm" :disabled="busy || fetching">保存配置</button>
      <button type="button" class="btn btn-ghost btn-sm" :disabled="busy || fetching || !config.configured" @click="submit(true)">测试已保存的配置</button>
    </div>
  </form>
  <section v-if="timezone" class="card ai-config">
    <h2>AI 助手每日额度</h2>
    <p class="small muted">默认额度适用于所有未单独设置的账号，包括新用户。设为 0 可停用。对话、推荐、总结和计划草案在所有空间共用额度，每日 0 时（{{ timezone }}）重置。</p>
    <form class="quota-row" @submit.prevent="saveQuota()">
      <div>
        <strong>全局默认额度</strong>
        <p class="small muted">当前每天 {{ defaultLimit }} 次</p>
      </div>
      <label>每日上限
        <input v-model.number="defaultDraft" type="number" min="0" max="2147483647" required :disabled="quotaBusy" />
      </label>
      <button class="btn btn-primary btn-sm" :disabled="quotaBusy">保存默认</button>
    </form>
    <form v-for="user in quotas" :key="user.id" class="quota-row" @submit.prevent="saveQuota(user)">
      <div>
        <strong>{{ user.display_name }}（@{{ user.username }}）</strong>
        <p class="small muted">{{ user.is_custom ? "单独设置" : "跟随默认" }} · 今日已用 {{ user.used }}/{{ user.daily_limit }} 次</p>
      </div>
      <label>每日上限
        <input v-model.number="user.draft" :placeholder="String(user.daily_limit)" type="number" min="0" max="2147483647" required :disabled="quotaBusy" />
      </label>
      <div class="quota-actions">
        <button class="btn btn-primary btn-sm" :disabled="quotaBusy">单独保存</button>
        <button v-if="user.is_custom" type="button" class="btn btn-ghost btn-sm" :disabled="quotaBusy" @click="saveQuota(user, true)">恢复默认</button>
      </div>
    </form>
  </section>
</template>

<style scoped>
.ai-config { display:grid; gap:14px; max-width:640px }
.ai-config label { display:grid; gap:6px; min-width:0 }
.ai-config .key-choice { display:flex; align-items:center }
.ai-config select { min-width:0; max-width:100% }
.quota-row { display:grid; grid-template-columns:1fr 6rem auto; align-items:center; gap:10px; overflow-wrap:anywhere }
.quota-actions { display:grid; gap:4px }
.quota-row input { min-width:0; width:100% }
</style>
