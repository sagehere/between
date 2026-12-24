<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { get, post, put, pushNames, errorMessage } from "../api";
import { toast } from "../store";

const status = ref<Record<string, { configured: boolean; mode: string }>>({});
const forms = reactive<Record<string, { mode: string; token: string; secret: string }>>({});
const windowOrigin = window.location.origin;
const busy = ref(false);
const friend = reactive({ request_id: "", friend_token: "" });

async function sendFriendCode() {
  busy.value = true;
  try {
    await post("/api/push/admin/pushplus/friend", friend);
    friend.request_id = friend.friend_token = "";
    toast("验证码已提交，请成员在原账号页完成绑定", "success");
  } catch (e) {
    toast(errorMessage(e), "error");
  } finally {
    busy.value = false;
  }
}

function hasChanges(channel: string) {
  const form = forms[channel];
  return form.mode !== status.value[channel].mode ||
    (form.mode === "admin" && !!(form.token || form.secret));
}

onMounted(async () => {
  try {
    status.value = await get("/api/push/admin");
    for (const channel in status.value) {
      forms[channel] = { mode: status.value[channel].mode, token: "", secret: "" };
    }
  } catch (e) {
    toast(errorMessage(e), "error");
  }
});

async function save(channel: string, test = false) {
  const path = "/api/push/admin/" + channel;
  const form = forms[channel];
  if (!test && status.value[channel].configured &&
      !window.confirm("更换发送账号将使原绑定失效。切换至服务器配置或停用会清除后台密钥。继续保存？")) return;
  busy.value = true;
  try {
    if (test) {
      await post(path + "/test");
      toast("当前凭据验证成功，请在账号页测试收信", "success");
    } else {
      status.value = await put(path, form);
      form.token = form.secret = "";
      toast(form.mode === "admin" ? "凭据已保存并隐藏，可直接测试" : "推送配置已保存", "success");
    }
  } catch (e) {
    toast(errorMessage(e), "error");
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section class="admin-panel">
    <h2>推送配置</h2>
    <p class="muted small">后台配置优先于服务器环境变量。保存时请填写完整凭据，已保存的密钥不会回显。停用后不会自动使用服务器配置。</p>
    <template v-for="(name, channel) in pushNames" :key="channel">
      <form v-if="forms[channel]" class="card mt-16" @submit.prevent="save(channel)">
        <div class="section-head">
          <h3>{{ name }}</h3>
          <span class="tag">{{ status[channel].configured ? (status[channel].mode === "admin" ? "后台已配置" : "服务器已配置") : status[channel].mode === "off" ? "已停用" : "未配置" }}</span>
        </div>
        <p class="small muted">{{ channel === 'pushplus' ? '请在 PushPlus 设置安全 IP，并将回调地址设为 ' + windowOrigin + '/api/push/pushplus/callback' : '使用专用机器人，请勿同时启用 Webhook 或其他轮询程序。' }}</p>
        <label>配置来源
          <select v-model="forms[channel].mode">
            <option value="env">服务器 .env</option>
            <option value="admin">管理后台</option>
            <option value="off">停用</option>
          </select>
        </label>
        <template v-if="forms[channel].mode === 'admin'">
          <label>{{ channel === "pushplus" ? "用户 Token" : "Bot Token" }}
            <input type="password" v-model.trim="forms[channel].token" autocomplete="new-password"
              :placeholder="status[channel].mode === 'admin' ? '已保存 ••••••（已隐藏）' : '请输入 Token'" required />
          </label>
          <label v-if="channel === 'pushplus'">SecretKey
            <input type="password" v-model.trim="forms[channel].secret" autocomplete="new-password"
              :placeholder="status[channel].mode === 'admin' ? '已保存 ••••••（已隐藏）' : '请输入 SecretKey'" required />
          </label>
        </template>
        <div class="button-row mt-12">
          <button class="btn btn-primary btn-sm" :disabled="busy || !hasChanges(channel)">保存配置</button>
          <button type="button" class="btn btn-ghost btn-sm" :disabled="busy || hasChanges(channel) || !status[channel].configured" @click="save(channel, true)">测试已保存的配置</button>
        </div>
      </form>
      <details v-if="channel === 'pushplus' && status[channel]?.configured" class="card mt-12">
        <summary>已有好友辅助绑定</summary>
        <form @submit.prevent="sendFriendCode">
          <p class="small muted">核对成员身份后，用当前发送账号打开 PushPlus 的「我的好友」，复制该成员的好友令牌。请勿填写用户 Token 或索取成员的验证码。</p>
          <label>成员提供的申请编号
            <input v-model.trim="friend.request_id" required pattern="[a-f0-9]{12}" placeholder="12 位申请编号" />
          </label>
          <label>好友令牌
            <input v-model.trim="friend.friend_token" type="password" autocomplete="new-password" minlength="32" maxlength="32" required />
          </label>
          <button :disabled="busy" class="btn btn-primary btn-sm mt-12">发送绑定验证码</button>
        </form>
      </details>
    </template>
  </section>
</template>
<style scoped>
label { display: grid; gap: 6px; margin-top: 14px; }
p { overflow-wrap: anywhere; }
</style>
