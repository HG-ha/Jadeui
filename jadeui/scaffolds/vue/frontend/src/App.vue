<template>
  <main class="page">
    <h1>{{TITLE}}</h1>
    <p>Vue 3 + Vite + JadeUI</p>
    <button @click="ping">调用 Python IPC</button>
    <p v-if="reply" class="reply">{{ reply }}</p>
  </main>
</template>

<script setup>
import { ref } from "vue";

const reply = ref("");

async function ping() {
  if (!window.jade || !window.jade.invoke) {
    reply.value = "jade bridge 不可用（请在 JadeUI 窗口中运行）";
    return;
  }
  try {
    const result = await window.jade.invoke("ping", "hello from vue");
    reply.value = String(result ?? "ok");
  } catch (err) {
    reply.value = String(err);
  }
}
</script>

<style>
.page {
  font-family: "Segoe UI", system-ui, sans-serif;
  min-height: 100vh;
  display: grid;
  place-content: center;
  gap: 12px;
  text-align: center;
}
button {
  padding: 8px 16px;
  border-radius: 8px;
  border: 1px solid #ddd;
  cursor: pointer;
}
.reply {
  opacity: 0.75;
}
</style>
