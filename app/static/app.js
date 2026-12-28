/* Easy Auto-Dialogue in IELTS — Frontend Controller (v2.0) */

const state = {
  selectedMode: "full_mock",
  topics: [],
  presets: [],
  activeSession: null,
  activeTopic: null,
  messages: [],
  isRecording: false,
  recordStartTime: 0,
  lastRecordingDurationSec: 0,
  recognition: null,
  mediaRecorder: null,
  audioChunks: [],
  timerInterval: null,
  timerRemaining: 60,
  replayCancelToken: 0,
  selectedReplayDate: "",
  accessToken: localStorage.getItem("ielts_access_token") || "",
};

const MODE_LABELS = {
  full_mock: "全真模考",
  casual: "💬 日常闲聊",
  part1: "Part 1 专项",
  part2: "Part 2 话题卡",
  part3: "Part 3 深度讨论",
  free: "自由陪练",
};

function $(id) {
  return document.getElementById(id);
}

function showToast(msg, duration = 2800) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.remove("show"), duration);
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function apiFetch(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (state.accessToken) {
    headers["X-Access-Token"] = state.accessToken;
  }
  if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(options.json);
    delete options.json;
  }
  const resp = await fetch(path, { ...options, headers });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const data = await resp.json();
      detail = data.detail || detail;
    } catch (_) {}
    throw new Error(detail);
  }
  const ct = resp.headers.get("content-type") || "";
  if (ct.includes("application/json")) return resp.json();
  return resp;
}

function formatUptime(sec) {
  const s = Math.floor(sec || 0);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${s % 60}s`;
  return `${s}s`;
}

// ============================================================================
// Navigation & Status
// ============================================================================
function switchView(viewName) {
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === viewName);
  });
  document.querySelectorAll(".view").forEach((v) => {
    v.classList.toggle("active", v.id === `view-${viewName}`);
  });
  if (viewName === "replay") loadReplayView();
  if (viewName === "analytics") loadAnalytics();
  if (viewName === "vocab") loadVocabulary();
  if (viewName === "settings") {
    loadConfig();
    loadDesktopSettings();
    loadStorageInfo();
    loadCorpusStats();
  }
}

async function refreshStatus() {
  try {
    const st = await apiFetch("/api/status");
    const isDemo = st.mode === "demo";
    $("statusDot").className = `dot ${isDemo ? "dot-demo" : "dot-online"}`;
    $("statusModeText").textContent = isDemo ? "离线 Demo 模式 (在线)" : "Live API 在线运行";
    $("statusModelText").textContent = `${st.llm_model} • ${st.corpus_questions || 0}题语料 • ${formatUptime(st.uptime_seconds)}`;
    $("statusQuotaText").textContent = `今日请求: ${st.daily_usage.request_count} / ${st.daily_request_limit}`;
  } catch (err) {
    $("statusDot").className = "dot";
    $("statusModeText").textContent = "需要配置或检查服务";
    $("statusModelText").textContent = err.message;
  }
}

async function loadTopics() {
  const data = await apiFetch("/api/topics");
  state.topics = data.topics || [];
  const sel = $("topicSelect");
  sel.innerHTML = `<option value="random">🎲 随机抽题（从开源语料库抽取）</option>`;
  state.topics.forEach((t) => {
    const opt = document.createElement("option");
    opt.value = t.id;
    opt.textContent = `[${t.category}] ${t.title_zh} — ${t.title}`;
    sel.appendChild(opt);
  });
}

async function loadRecentSessions() {
  try {
    const data = await apiFetch("/api/sessions?limit=15");
    const list = $("recentSessionsList");
    const sessions = data.sessions || [];
    if (!sessions.length) {
      list.innerHTML = `<div class="empty-hint">暂无练习记录</div>`;
      return;
    }
    list.innerHTML = sessions
      .map(
        (s) => `
      <div class="recent-item" data-id="${s.id}">
        <div class="recent-item-title">${escapeHtml(s.topic_title)}</div>
        <div class="recent-item-meta">
          <span>${escapeHtml(MODE_LABELS[s.mode] || s.mode)} • ${s.local_date || ""}</span>
          ${s.overall_band ? `<span class="band-pill">Band ${s.overall_band}</span>` : `<span>${s.message_count}条</span>`}
        </div>
      </div>`
      )
      .join("");
    list.querySelectorAll(".recent-item").forEach((el) => {
      el.addEventListener("click", () => openExistingSession(el.dataset.id));
    });
  } catch (_) {}
}

// ============================================================================
// Practice Studio & Casual Daily Companion
// ============================================================================
async function startNewSession(forcedMode = null) {
  const mode = forcedMode || state.selectedMode;
  const btn = $("startSessionBtn");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "正在启动对话...";
  }
  try {
    const payload = {
      mode,
      topic_id: mode === "casual" ? "casual-daily-chat" : $("topicSelect").value,
      examiner_style: $("styleSelect").value,
      target_band: parseFloat($("targetBandSelect").value),
      inline_coaching: $("inlineCoachingCheck").checked,
    };
    const data = await apiFetch("/api/sessions", { method: "POST", json: payload });
    enterSession(data.session, data.topic, data.messages);
    loadRecentSessions();
    if (data.messages.length && $("autoTtsToggle").checked) {
      speakText(data.messages[0].content);
    }
  } catch (err) {
    showToast(`启动失败: ${err.message}`);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "🚀 开始对话";
    }
  }
}

async function openExistingSession(sessionId) {
  try {
    const data = await apiFetch(`/api/sessions/${sessionId}`);
    switchView("practice");
    enterSession(data.session, data.topic, data.messages);
    if (data.session.evaluation) {
      renderEvaluationReport(data.session.evaluation.report);
    }
  } catch (err) {
    showToast(`打开会话失败: ${err.message}`);
  }
}

function enterSession(session, topic, messages) {
  state.activeSession = session;
  state.activeTopic = topic;
  state.messages = messages || [];

  $("setupPanel").classList.add("hidden");
  $("sessionWorkspace").classList.remove("hidden");
  $("reportPanel").classList.add("hidden");

  const isCasual = session.mode === "casual";
  $("activeTopicTitle").textContent = isCasual
    ? "💬 日常英文闲聊陪伴"
    : `${topic.title_zh} — ${topic.title}`;
  $("activeSessionMeta").textContent = isCasual
    ? "随时聊聊你在干嘛、心情如何（非考试模式）"
    : `模式: ${MODE_LABELS[session.mode] || session.mode} • 目标 Band ${session.target_band}`;

  $("partSwitcher").classList.toggle("hidden", isCasual);
  $("evaluateBtn").classList.toggle("hidden", isCasual);

  updatePartUI(isCasual ? 1 : session.current_part);
  if (!isCasual && topic.part2_cue_card) {
    renderCueCard(topic);
  } else {
    $("cueCardPanel").classList.add("hidden");
  }
  renderMessages();
}

function updatePartUI(part) {
  document.querySelectorAll(".part-pill").forEach((btn) => {
    btn.classList.toggle("active", parseInt(btn.dataset.part, 10) === part);
  });
  const cuePanel = $("cueCardPanel");
  if (part === 2 && state.activeSession?.mode !== "casual") {
    cuePanel.classList.remove("hidden");
  } else {
    cuePanel.classList.add("hidden");
  }
}

function renderCueCard(topic) {
  const cue = topic.part2_cue_card;
  $("cueCardPrompt").textContent = cue.prompt;
  $("cueCardBullets").innerHTML = (cue.bullets || []).map((b) => `<li>${escapeHtml(b)}</li>`).join("");
}

function renderMessages() {
  const stream = $("chatStream");
  stream.innerHTML = "";
  const isCasual = state.activeSession?.mode === "casual";
  state.messages.forEach((m) => {
    const row = document.createElement("div");
    row.className = `msg-row ${m.role}`;

    const bubble = document.createElement("div");
    bubble.className = "msg-bubble";
    bubble.textContent = m.content;
    row.appendChild(bubble);

    const meta = document.createElement("div");
    meta.className = "msg-meta";
    if (m.role === "assistant") {
      meta.innerHTML = `<span>${isCasual ? "AI 语伴" : `Part ${m.part} • 考官`}</span>`;
      const playBtn = document.createElement("button");
      playBtn.className = "btn-link";
      playBtn.textContent = "🔊 朗读";
      playBtn.onclick = () => speakText(m.content);
      meta.appendChild(playBtn);
    } else {
      const wpm =
        m.duration_sec >= 3 && m.word_count > 0
          ? ` • ~${Math.round(m.word_count / (m.duration_sec / 60))} WPM`
          : "";
      meta.textContent = `${isCasual ? "我" : `Part ${m.part}`} • ${m.word_count || 0} 词${wpm}`;
    }
    row.appendChild(meta);

    if (m.coaching) {
      const c = m.coaching;
      const box = document.createElement("div");
      box.className = "coaching-box";
      box.innerHTML = `
        ${c.quick_tip_zh ? `<div><strong>💡 实时点评：</strong>${escapeHtml(c.quick_tip_zh)}</div>` : ""}
        ${c.best_answer ? `<div><strong>🏆 最佳答案参考：</strong>${escapeHtml(c.best_answer)}</div>` : ""}
        ${!c.best_answer && c.upgraded_sentence ? `<div><strong>✨ 高分润色：</strong>${escapeHtml(c.upgraded_sentence)}</div>` : ""}
        ${c.key_phrase ? `<div><strong>📌 地道搭配：</strong>${escapeHtml(c.key_phrase)}</div>` : ""}
      `;
      if (c.key_phrase) {
        const saveBtn = document.createElement("button");
        saveBtn.className = "btn-link";
        saveBtn.style.alignSelf = "flex-start";
        saveBtn.textContent = "+ 收藏到地道表达本";
        saveBtn.onclick = () => quickSavePhrase(c.key_phrase, c.best_answer || c.upgraded_sentence || "");
        box.appendChild(saveBtn);
      }
      row.appendChild(box);
    }

    stream.appendChild(row);
  });
  stream.scrollTop = stream.scrollHeight;
}

async function quickSavePhrase(phraseLine, example) {
  const parts = phraseLine.split(/—|–|-|:/);
  const expr = (parts[0] || phraseLine).trim();
  const meaning = (parts.slice(1).join(" ") || "").trim();
  try {
    await apiFetch("/api/vocabulary", {
      method: "POST",
      json: {
        expression: expr,
        meaning_zh: meaning,
        example,
        category: state.activeTopic?.category || "Speaking",
        source_session_id: state.activeSession?.id || null,
      },
    });
    showToast(`已收藏「${expr}」到地道表达本`);
  } catch (err) {
    showToast(`收藏失败: ${err.message}`);
  }
}

async function sendAnswer() {
  if (!state.activeSession) return;
  const input = $("answerInput");
  const text = input.value.trim();
  if (!text) return;

  const btn = $("sendAnswerBtn");
  btn.disabled = true;
  btn.textContent = "思考中...";
  input.value = "";

  const duration = state.lastRecordingDurationSec || 0;
  state.lastRecordingDurationSec = 0;

  state.messages.push({
    role: "user",
    content: text,
    part: state.activeSession.current_part,
    word_count: text.split(/\s+/).filter(Boolean).length,
    duration_sec: duration,
  });
  renderMessages();

  try {
    const res = await apiFetch(`/api/sessions/${state.activeSession.id}/message`, {
      method: "POST",
      json: { content: text, duration_sec: duration },
    });
    state.messages.pop();
    state.messages.push(res.user_message, res.assistant_message);
    if (res.current_part !== state.activeSession.current_part) {
      state.activeSession.current_part = res.current_part;
      updatePartUI(res.current_part);
      showToast(`已进入 IELTS Part ${res.current_part}`);
    }
    renderMessages();
    refreshStatus();
    if ($("autoTtsToggle").checked) {
      speakText(res.assistant_message.content);
    }
  } catch (err) {
    showToast(`发送失败: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "发送回答 ↵";
  }
}

async function switchPart(part) {
  if (!state.activeSession) return;
  try {
    const res = await apiFetch(`/api/sessions/${state.activeSession.id}/part`, {
      method: "POST",
      json: { part },
    });
    state.activeSession = res.session;
    state.messages.push(res.message);
    updatePartUI(part);
    renderMessages();
    if ($("autoTtsToggle").checked) speakText(res.message.content);
  } catch (err) {
    showToast(`切换 Part 失败: ${err.message}`);
  }
}

async function evaluateCurrentSession() {
  if (!state.activeSession) return;
  const btn = $("evaluateBtn");
  btn.disabled = true;
  btn.textContent = "正在生成官方四维评分...";
  try {
    const res = await apiFetch(`/api/sessions/${state.activeSession.id}/evaluate`, {
      method: "POST",
    });
    renderEvaluationReport(res.evaluation.report);
    loadRecentSessions();
    refreshStatus();
    showToast(`评分完成！已自动收录 ${res.saved_vocabulary_count} 条高分表达`);
  } catch (err) {
    showToast(`评分失败: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "📊 结束并评分";
  }
}

function renderEvaluationReport(report) {
  $("cueCardPanel").classList.add("hidden");
  const panel = $("reportPanel");
  panel.classList.remove("hidden");
  const sc = report.scores || {};
  const criteria = [
    ["Fluency & Coherence 流利连贯", sc.fluency_coherence],
    ["Lexical Resource 词汇资源", sc.lexical_resource],
    ["Grammar 语法广度与准确", sc.grammatical_range_accuracy],
    ["Pronunciation 发音与表达", sc.pronunciation],
  ];

  const rewritesHtml = (report.upgraded_rewrites || [])
    .map(
      (r) => `
      <div class="rewrite-item">
        <div><strong>原句：</strong>${escapeHtml(r.original)}</div>
        <div style="color:#34d399;margin-top:4px;"><strong>高分升级：</strong>${escapeHtml(r.upgraded)}</div>
        <div style="color:#94a3b8;margin-top:4px;">${escapeHtml(r.reason_zh)}</div>
      </div>`
    )
    .join("");

  const planHtml = (report.action_plan || []).map((p) => `<li>${escapeHtml(p)}</li>`).join("");

  panel.innerHTML = `
    <div class="report-header">
      <div>
        <h3>🏆 雅思口语官方四维评分报告</h3>
        <p style="font-size:13.5px;color:#cbd5e1;margin-top:4px;">${escapeHtml(report.summary_zh || "")}</p>
      </div>
      <div class="overall-badge">Band ${report.overall_band}</div>
    </div>
    <div class="criteria-grid">
      ${criteria
        .map(
          ([title, item]) => `
        <div class="criterion-card">
          <div class="criterion-head">
            <span>${title}</span>
            <span class="band-pill">${item?.band ?? "-"}</span>
          </div>
          <div style="color:#a7f3d0;margin-bottom:4px;">✓ ${escapeHtml(item?.strengths_zh || "")}</div>
          <div style="color:#fde68a;">△ ${escapeHtml(item?.improvements_zh || "")}</div>
        </div>`
        )
        .join("")}
    </div>
    ${rewritesHtml ? `<h4 style="margin:10px 0 8px;">✨ 逐句高分润色对比</h4>${rewritesHtml}` : ""}
    ${planHtml ? `<h4 style="margin:10px 0 6px;">🎯 下一步提分行动清单</h4><ul style="padding-left:18px;font-size:13px;color:#cbd5e1;">${planHtml}</ul>` : ""}
    <div style="margin-top:14px;">
      <button class="btn-primary" onclick="window._goTodayReplay()">🔁 前往今日对话回放与最佳答案对照</button>
    </div>
  `;
  panel.scrollIntoView({ behavior: "smooth" });
}

// ============================================================================
// Date-Grouped Conversation Replay & Best Answers
// ============================================================================
async function loadReplayView(explicitDate = null) {
  try {
    const datesData = await apiFetch("/api/replay/dates");
    const today = datesData.today;
    const dates = datesData.dates || [];

    const targetDate = explicitDate || state.selectedReplayDate || today;
    state.selectedReplayDate = targetDate;
    $("replayDatePicker").value = targetDate;

    const pillsEl = $("replayDatePills");
    const hasToday = dates.some((d) => d.date === today);
    const pillItems = hasToday
      ? dates
      : [{ date: today, is_today: true, session_count: 0 }, ...dates];

    pillsEl.innerHTML = pillItems
      .slice(0, 14)
      .map(
        (d) => `
      <button type="button" class="date-pill ${d.date === targetDate ? "active" : ""}" data-date="${d.date}">
        ${d.is_today ? `今天 (${d.date})` : d.date} • ${d.session_count}场
      </button>`
      )
      .join("");
    pillsEl.querySelectorAll(".date-pill").forEach((btn) => {
      btn.addEventListener("click", () => loadReplayView(btn.dataset.date));
    });

    const data = await apiFetch(`/api/replay/by-date?date=${encodeURIComponent(targetDate)}`);
    renderReplaySessions(data);
  } catch (err) {
    $("replaySessionsContainer").innerHTML = `<div class="empty-hint">加载回放失败: ${escapeHtml(err.message)}</div>`;
  }
}

function renderReplaySessions(data) {
  const container = $("replaySessionsContainer");
  const sessions = data.sessions || [];
  if (!sessions.length) {
    container.innerHTML = `<div class="card"><div class="empty-hint">${escapeHtml(data.date)} 暂无对话记录。去「🎙️ 口语对练」或按全局快捷键开启一段英文对话吧！</div></div>`;
    return;
  }

  container.innerHTML = sessions
    .map((item) => {
      const s = item.session;
      const turns = item.turns || [];
      const hasMissingBest = turns.some((t) => !t.best_answer);
      const turnsHtml = turns.length
        ? turns
            .map(
              (t) => `
          <div class="replay-turn-card" id="replay-turn-${s.id}-${t.turn}">
            <div class="replay-q">
              <strong>Q${t.turn} (${s.mode === "casual" ? "日常提问" : `Part ${t.part}`})：</strong>
              ${escapeHtml(t.question)}
              <button class="btn-link" style="margin-left:8px;" onclick="window._speakExpr(${JSON.stringify(t.question)})">🔊 听提问</button>
            </div>
            <div class="replay-user">
              <div style="font-size:12px;color:#a5b4fc;margin-bottom:3px;">🗣️ 你的回答（${t.word_count} 词）</div>
              <div>${escapeHtml(t.user_answer)}</div>
            </div>
            <div class="replay-best">
              <div class="replay-best-head">
                <span>🏆 最佳答案参考 (Best Answer)</span>
                ${
                  t.best_answer
                    ? `<button class="btn-link" onclick="window._speakExpr(${JSON.stringify(t.best_answer)})">🔊 朗读最佳答案</button>`
                    : ""
                }
              </div>
              <div>${
                t.best_answer
                  ? escapeHtml(t.best_answer)
                  : `<span style="color:#94a3b8;">暂未生成本轮最佳答案，点击上方「✨ 补全最佳答案」即可一键生成。</span>`
              }</div>
              ${t.quick_tip_zh ? `<div style="font-size:12px;color:#cbd5e1;margin-top:6px;">💡 ${escapeHtml(t.quick_tip_zh)}</div>` : ""}
              ${t.key_phrase ? `<div style="font-size:12px;color:#fcd34d;margin-top:4px;">📌 ${escapeHtml(t.key_phrase)}</div>` : ""}
            </div>
          </div>`
            )
            .join("")
        : `<div class="empty-hint">该会话尚无完整问答轮次。</div>`;

      return `
      <div class="replay-session-card" data-session-id="${s.id}">
        <div class="replay-session-head">
          <div>
            <h3>${escapeHtml(s.topic_title)}</h3>
            <span class="sub-meta">
              ${escapeHtml(item.local_date)} ${escapeHtml(item.local_time)} • ${escapeHtml(MODE_LABELS[s.mode] || s.mode)} • 共 ${turns.length} 轮问答
              ${s.evaluation ? ` • <span class="band-pill">Band ${s.evaluation.overall_band}</span>` : ""}
            </span>
          </div>
          <div class="replay-controls">
            ${
              hasMissingBest
                ? `<button class="btn-sm" onclick="window._backfillBest('${s.id}')">✨ 补全最佳答案</button>`
                : ""
            }
            <button class="btn-sm" onclick="window._playReplaySequence('${s.id}', 'user')">▶ 回放我的对话</button>
            <button class="btn-accent btn-sm" onclick="window._playReplaySequence('${s.id}', 'best')">▶ 顺序听最佳答案</button>
            <button class="btn-sm btn-ghost" onclick="window._openSession('${s.id}')">继续对话</button>
          </div>
        </div>
        ${turnsHtml}
      </div>`;
    })
    .join("");

  // Cache turns in memory for sequential audio replay
  window._replayTurnsBySession = {};
  sessions.forEach((item) => {
    window._replayTurnsBySession[item.session.id] = item.turns || [];
  });
}

async function playReplaySequence(sessionId, mode) {
  stopReplayAudio();
  const turns = (window._replayTurnsBySession || {})[sessionId] || [];
  if (!turns.length) {
    showToast("该会话没有可回放的对话轮次");
    return;
  }
  const token = ++state.replayCancelToken;
  const rate = parseFloat($("replayRateSelect").value) || 1.0;
  showToast(mode === "best" ? "开始顺序朗读：提问 → 最佳答案" : "开始顺序回放：提问 → 我的回答");

  for (const t of turns) {
    if (token !== state.replayCancelToken) break;
    const card = document.getElementById(`replay-turn-${sessionId}-${t.turn}`);
    if (card) {
      card.classList.add("playing");
      card.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
    await speakTextAwait(t.question, rate, token);
    if (token !== state.replayCancelToken) break;
    const answerText = mode === "best" ? t.best_answer || t.user_answer : t.user_answer;
    if (answerText) {
      await speakTextAwait(answerText, rate, token);
    }
    if (card) card.classList.remove("playing");
  }
}

function stopReplayAudio() {
  state.replayCancelToken++;
  if ("speechSynthesis" in window) {
    window.speechSynthesis.cancel();
  }
  document.querySelectorAll(".replay-turn-card.playing").forEach((el) => el.classList.remove("playing"));
}

function speakTextAwait(text, rate, token) {
  return new Promise((resolve) => {
    if (!text || token !== state.replayCancelToken || !("speechSynthesis" in window)) {
      resolve();
      return;
    }
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    const voices = window.speechSynthesis.getVoices();
    const gbVoice =
      voices.find((v) => v.lang === "en-GB" && /Natural|Google|Libby|Sonia|Ryan/i.test(v.name)) ||
      voices.find((v) => v.lang === "en-GB") ||
      voices.find((v) => v.lang.startsWith("en"));
    if (gbVoice) utter.voice = gbVoice;
    utter.lang = gbVoice ? gbVoice.lang : "en-GB";
    utter.rate = rate;
    utter.onend = () => resolve();
    utter.onerror = () => resolve();
    window.speechSynthesis.speak(utter);
  });
}

// ============================================================================
// Voice Pipeline (Browser Web Speech + OpenAI Whisper/TTS)
// ============================================================================
async function speakText(text) {
  if (!text) return;
  const engine = $("voiceEngineSelect")?.value || "browser";
  if (engine === "api") {
    try {
      const resp = await apiFetch("/api/audio/tts", {
        method: "POST",
        json: { text },
      });
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audio.onended = () => URL.revokeObjectURL(url);
      await audio.play();
      return;
    } catch (err) {
      showToast(`TTS API 不可用，已切换浏览器英式发音 (${err.message})`);
    }
  }
  if ("speechSynthesis" in window) {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    const voices = window.speechSynthesis.getVoices();
    const gbVoice =
      voices.find((v) => v.lang === "en-GB" && /Natural|Google|Libby|Sonia|Ryan/i.test(v.name)) ||
      voices.find((v) => v.lang === "en-GB") ||
      voices.find((v) => v.lang.startsWith("en"));
    if (gbVoice) utter.voice = gbVoice;
    utter.lang = gbVoice ? gbVoice.lang : "en-GB";
    utter.rate = 0.98;
    window.speechSynthesis.speak(utter);
  }
}

async function toggleRecording() {
  if (state.isRecording) stopRecording();
  else await startRecording();
}

async function startRecording() {
  const engine = $("voiceEngineSelect").value;
  state.recordStartTime = Date.now();

  if (engine === "api") {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      state.audioChunks = [];
      state.mediaRecorder = new MediaRecorder(stream);
      state.mediaRecorder.ondataavailable = (e) => {
        if (e.data.size > 0) state.audioChunks.push(e.data);
      };
      state.mediaRecorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(state.audioChunks, { type: "audio/webm" });
        $("liveSpeechStatus").textContent = "正在通过 Whisper API 转写语音...";
        try {
          const fd = new FormData();
          fd.append("file", blob, "speech.webm");
          const res = await apiFetch("/api/audio/stt", { method: "POST", body: fd });
          $("answerInput").value = ($("answerInput").value + " " + (res.text || "")).trim();
          $("liveSpeechStatus").textContent = "转写完成，确认无误后点击发送";
        } catch (err) {
          $("liveSpeechStatus").textContent = `Whisper 转写失败: ${err.message}`;
        }
      };
      state.mediaRecorder.start();
      setRecordingUI(true, "正在录音（Whisper API）... 点击停止");
      return;
    } catch (err) {
      showToast(`无法访问麦克风: ${err.message}`);
      return;
    }
  }

  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRec) {
    showToast("当前浏览器不支持免费 Web Speech API，请使用 Chrome/Edge 或切换到 Whisper API 模式");
    return;
  }

  const rec = new SpeechRec();
  rec.lang = "en-US";
  rec.continuous = true;
  rec.interimResults = true;
  let finalTranscript = $("answerInput").value ? $("answerInput").value + " " : "";

  rec.onresult = (event) => {
    let interim = "";
    for (let i = event.resultIndex; i < event.results.length; i++) {
      if (event.results[i].isFinal) finalTranscript += event.results[i][0].transcript + " ";
      else interim += event.results[i][0].transcript;
    }
    $("answerInput").value = (finalTranscript + interim).trim();
  };
  rec.onerror = (event) => {
    $("liveSpeechStatus").textContent = `语音识别提示: ${event.error}`;
    setRecordingUI(false);
  };
  rec.onend = () => {
    if (state.isRecording) setRecordingUI(false);
  };
  state.recognition = rec;
  rec.start();
  setRecordingUI(true, "正在聆听你的英文回答... 点击停止");
}

function stopRecording() {
  state.lastRecordingDurationSec = Math.max(1, (Date.now() - state.recordStartTime) / 1000);
  if (state.recognition) {
    try {
      state.recognition.stop();
    } catch (_) {}
    state.recognition = null;
  }
  if (state.mediaRecorder && state.mediaRecorder.state !== "inactive") {
    state.mediaRecorder.stop();
  }
  setRecordingUI(false, `录音结束（${Math.round(state.lastRecordingDurationSec)}秒），可直接发送或修改文字`);
}

function setRecordingUI(recording, hintText) {
  state.isRecording = recording;
  $("micBtn").classList.toggle("recording", recording);
  $("micLabel").textContent = recording ? "停止录音" : "点击说话";
  if (hintText) $("liveSpeechStatus").textContent = hintText;
}

// ============================================================================
// Part 2 Timers
// ============================================================================
function startCountdown(seconds, label) {
  clearInterval(state.timerInterval);
  state.timerRemaining = seconds;
  $("timerLabel").textContent = label;
  updateTimerDisplay();
  state.timerInterval = setInterval(() => {
    state.timerRemaining -= 1;
    updateTimerDisplay();
    if (state.timerRemaining <= 0) {
      clearInterval(state.timerInterval);
      showToast(`⏰ ${label} 结束！`);
    }
  }, 1000);
}

function updateTimerDisplay() {
  const m = String(Math.floor(Math.max(0, state.timerRemaining) / 60)).padStart(2, "0");
  const s = String(Math.max(0, state.timerRemaining) % 60).padStart(2, "0");
  $("timerDisplay").textContent = `${m}:${s}`;
}

// ============================================================================
// Analytics, Vocabulary & Settings Views
// ============================================================================
async function loadAnalytics() {
  try {
    const [an, sess] = await Promise.all([
      apiFetch("/api/analytics"),
      apiFetch("/api/sessions?limit=30"),
    ]);

    $("kpiGrid").innerHTML = `
      <div class="kpi-card"><div class="kpi-label">累计练习场次</div><div class="kpi-value">${an.total_sessions}</div></div>
      <div class="kpi-card"><div class="kpi-label">平均总分 (Overall)</div><div class="kpi-value">${an.averages.overall || "—"}</div></div>
      <div class="kpi-card"><div class="kpi-label">累计口语输出词数</div><div class="kpi-value">${an.total_user_words}</div></div>
      <div class="kpi-card"><div class="kpi-label">最需突破短板</div><div class="kpi-value" style="font-size:17px;color:#fbbf24;">${escapeHtml(an.weakest_area || "完成首场评分后解锁")}</div></div>
    `;

    renderTrendSvg(an.history || []);
    const rows = sess.sessions || [];
    if (!rows.length) {
      $("historyTableContainer").innerHTML = `<div class="empty-hint">还没有练习记录，去「口语对练」开始第一场吧！</div>`;
      return;
    }
    $("historyTableContainer").innerHTML = `
      <table class="history-table">
        <thead><tr><th>日期</th><th>话题</th><th>模式</th><th>消息数</th><th>总分</th><th>操作</th></tr></thead>
        <tbody>
          ${rows
            .map(
              (r) => `
            <tr>
              <td>${escapeHtml(r.local_date || "")}</td>
              <td>${escapeHtml(r.topic_title)}</td>
              <td>${escapeHtml(MODE_LABELS[r.mode] || r.mode)}</td>
              <td>${r.message_count}</td>
              <td>${r.overall_band ? `<span class="band-pill">Band ${r.overall_band}</span>` : "—"}</td>
              <td>
                <button class="btn-sm" onclick="window._replayDate('${r.local_date}')">回放</button>
                <button class="btn-sm" onclick="window._openSession('${r.id}')">继续</button>
                <button class="btn-danger" onclick="window._deleteSession('${r.id}')">删除</button>
              </td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>`;
  } catch (err) {
    showToast(`加载数据失败: ${err.message}`);
  }
}

function renderTrendSvg(history) {
  const container = $("trendChartContainer");
  if (!history.length) {
    container.innerHTML = `<div class="empty-hint">完成至少 1 场评分后，这里会展示你的雅思分数成长曲线。</div>`;
    return;
  }
  const w = 680;
  const h = 170;
  const pad = 28;
  const stepX = history.length > 1 ? (w - pad * 2) / (history.length - 1) : 0;
  const points = history.map((item, i) => {
    const x = history.length > 1 ? pad + i * stepX : w / 2;
    const y = h - pad - ((item.overall_band - 4.0) / 5.0) * (h - pad * 2);
    return { x, y: Math.max(pad, Math.min(h - pad, y)), band: item.overall_band, label: `#${i + 1}` };
  });
  const poly = points.map((p) => `${p.x},${p.y}`).join(" ");
  container.innerHTML = `
    <svg viewBox="0 0 ${w} ${h}" style="width:100%;max-height:200px;">
      <line x1="${pad}" y1="${h - pad}" x2="${w - pad}" y2="${h - pad}" stroke="#334155" />
      <polyline fill="none" stroke="#6366f1" stroke-width="3" points="${poly}" />
      ${points
        .map(
          (p) => `
        <circle cx="${p.x}" cy="${p.y}" r="5" fill="#10b981" />
        <text x="${p.x}" y="${p.y - 10}" fill="#e2e8f0" font-size="11" text-anchor="middle">${p.band}</text>
        <text x="${p.x}" y="${h - 8}" fill="#94a3b8" font-size="11" text-anchor="middle">${p.label}</text>`
        )
        .join("")}
    </svg>`;
}

async function loadVocabulary() {
  const onlyUnmastered = $("onlyUnmasteredCheck").checked;
  const data = await apiFetch(`/api/vocabulary?only_unmastered=${onlyUnmastered}`);
  const items = data.items || [];
  const grid = $("vocabGrid");
  if (!items.length) {
    grid.innerHTML = `<div class="empty-hint">暂无地道表达，练习时点击「收藏」或评分后会自动收录！</div>`;
    return;
  }
  grid.innerHTML = items
    .map(
      (v) => `
    <div class="vocab-card ${v.mastered ? "mastered" : ""}">
      <div class="vocab-head">
        <span class="vocab-expr">${escapeHtml(v.expression)}</span>
        <button class="btn-link" onclick="window._speakExpr(${JSON.stringify(v.expression)})">🔊</button>
      </div>
      <div style="font-size:13px;color:#e2e8f0;">${escapeHtml(v.meaning_zh)}</div>
      ${v.example ? `<div style="font-size:12.5px;color:#94a3b8;font-style:italic;">"${escapeHtml(v.example)}"</div>` : ""}
      <div class="vocab-actions">
        <button class="btn-sm" onclick="window._toggleVocab(${v.id}, ${!v.mastered})">${v.mastered ? "↩️ 标为待复习" : "✓ 标为已掌握"}</button>
        <button class="btn-danger" onclick="window._deleteVocab(${v.id})">删除</button>
      </div>
    </div>`
    )
    .join("");
}

async function addVocabulary() {
  const expression = $("vocabExprInput").value.trim();
  if (!expression) return;
  await apiFetch("/api/vocabulary", {
    method: "POST",
    json: {
      expression,
      meaning_zh: $("vocabMeaningInput").value.trim(),
      example: $("vocabExampleInput").value.trim(),
      category: "Custom",
    },
  });
  $("vocabExprInput").value = "";
  $("vocabMeaningInput").value = "";
  $("vocabExampleInput").value = "";
  loadVocabulary();
  showToast("已添加到地道表达本");
}

async function loadConfig() {
  try {
    const cfg = await apiFetch("/api/config");
    state.presets = cfg.presets || [];
    $("cfgBaseUrl").value = cfg.llm_base_url || "";
    $("cfgModel").value = cfg.llm_model || "";
    $("cfgApiKey").value = "";
    $("cfgKeyStatus").textContent = cfg.has_llm_api_key
      ? `（已配置: ${cfg.llm_api_key_masked}）`
      : "（未配置，当前为 Demo 模式）";
    $("cfgDailyLimit").value = cfg.daily_request_limit || 300;
    $("cfgTtsVoice").value = cfg.tts_voice || "fable";
    $("cfgDemoMode").checked = Boolean(cfg.demo_mode);
    $("cfgAccessToken").value = state.accessToken;

    $("presetChips").innerHTML = state.presets
      .map(
        (p) =>
          `<button type="button" class="preset-chip" data-url="${escapeHtml(p.base_url)}" data-model="${escapeHtml(p.models[0])}">${escapeHtml(p.name)}</button>`
      )
      .join("");
    $("presetChips").querySelectorAll(".preset-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        $("cfgBaseUrl").value = chip.dataset.url;
        $("cfgModel").value = chip.dataset.model;
        $("cfgDemoMode").checked = false;
        showToast(`已填入 ${chip.textContent} 模板，请填写 API Key 并保存`);
      });
    });
  } catch (err) {
    showToast(`读取设置失败: ${err.message}`);
  }
}

async function saveConfig() {
  const tokenVal = $("cfgAccessToken").value.trim();
  state.accessToken = tokenVal;
  localStorage.setItem("ielts_access_token", tokenVal);

  const payload = {
    llm_base_url: $("cfgBaseUrl").value.trim(),
    llm_model: $("cfgModel").value.trim(),
    daily_request_limit: parseInt($("cfgDailyLimit").value, 10) || 300,
    tts_voice: $("cfgTtsVoice").value,
    demo_mode: $("cfgDemoMode").checked,
  };
  const keyVal = $("cfgApiKey").value.trim();
  if (keyVal) payload.llm_api_key = keyVal;

  try {
    await apiFetch("/api/config", { method: "POST", json: payload });
    $("configFeedback").textContent = "✓ 配置已持久化保存";
    loadConfig();
    refreshStatus();
    showToast("API 配置已保存");
  } catch (err) {
    $("configFeedback").textContent = `保存失败: ${err.message}`;
  }
}

async function testConfig() {
  $("configFeedback").textContent = "正在测试 API 连通性...";
  try {
    const res = await apiFetch("/api/config/test", { method: "POST" });
    $("configFeedback").textContent = res.ok ? `✅ ${res.message}` : `❌ ${res.message}`;
  } catch (err) {
    $("configFeedback").textContent = `❌ 测试失败: ${err.message}`;
  }
}

// --- Desktop Settings (Autostart & Global Hotkey) ---
async function loadDesktopSettings() {
  try {
    const d = await apiFetch("/api/desktop/settings");
    $("cfgAutostart").checked = Boolean(d.autostart);
    $("cfgHotkey").value = d.hotkey || "Ctrl+Alt+Space";
  } catch (_) {}
}

async function saveDesktopSettings() {
  $("desktopFeedback").textContent = "正在应用桌面设置...";
  try {
    const res = await apiFetch("/api/desktop/settings", {
      method: "POST",
      json: {
        autostart: $("cfgAutostart").checked,
        hotkey: $("cfgHotkey").value.trim(),
      },
    });
    $("desktopFeedback").textContent = `✅ ${res.message}`;
    showToast(res.message);
  } catch (err) {
    $("desktopFeedback").textContent = `❌ ${err.message}`;
  }
}

// --- Storage Directory Management ---
async function loadStorageInfo() {
  try {
    const s = await apiFetch("/api/storage");
    $("cfgDataDir").value = s.data_dir || "";
    $("storageMetaInfo").textContent = `当前数据库：${s.db_path}（约 ${s.db_size_kb} KB）`;
  } catch (_) {}
}

async function pickStorageFolder() {
  try {
    const res = await apiFetch("/api/storage/pick-folder", { method: "POST" });
    if (res.selected) {
      $("cfgDataDir").value = res.selected;
      showToast("已选择目录，点击「更改并应用目录」生效");
    }
  } catch (err) {
    showToast(`选择文件夹失败: ${err.message}`);
  }
}

async function applyStorageDir() {
  const newDir = $("cfgDataDir").value.trim();
  if (!newDir) return;
  $("storageFeedback").textContent = "正在迁移并切换数据目录...";
  try {
    const res = await apiFetch("/api/storage/change", {
      method: "POST",
      json: {
        new_dir: newDir,
        copy_existing: $("cfgCopyExisting").checked,
      },
    });
    const copied = (res.copied_files || []).join(", ") || "无旧文件";
    $("storageFeedback").textContent = `✅ 已切换至 ${res.new_dir}（已迁移: ${copied}）`;
    loadStorageInfo();
    loadRecentSessions();
    refreshStatus();
    showToast("数据存放位置已更新并立即生效");
  } catch (err) {
    $("storageFeedback").textContent = `❌ ${err.message}`;
  }
}

async function openStorageFolder() {
  try {
    await apiFetch("/api/storage/open-folder", { method: "POST" });
  } catch (err) {
    showToast(`打开目录失败: ${err.message}`);
  }
}

// --- Open-Source Corpus Management ---
async function loadCorpusStats() {
  try {
    const st = await apiFetch("/api/corpus/stats");
    $("corpusStatsSummary").textContent =
      `${st.corpus_name} v${st.corpus_version}（${st.license}）• 共 ${st.total_topics} 个话题（含 ${st.custom_topics} 个自定义导入）• 合计 ${st.total_questions} 道题（Part 1: ${st.part1_questions} / Part 2: ${st.part2_cue_cards} / Part 3: ${st.part3_questions}）`;
  } catch (_) {}
}

async function uploadCorpusFile() {
  const input = $("corpusFileInput");
  if (!input.files || !input.files.length) {
    showToast("请先选择一个本地 .json 或 .jsonl 开源语料文件");
    return;
  }
  const fd = new FormData();
  fd.append("file", input.files[0]);
  $("corpusFeedback").textContent = "正在解析并导入开源语料...";
  try {
    const res = await apiFetch("/api/corpus/import", { method: "POST", body: fd });
    $("corpusFeedback").textContent = `✅ 成功导入 ${res.imported_topics} 个话题，当前总计 ${res.stats.total_questions} 道题！`;
    loadCorpusStats();
    loadTopics();
    refreshStatus();
  } catch (err) {
    $("corpusFeedback").textContent = `❌ 导入失败: ${err.message}`;
  }
}

async function syncCorpusFromUrl() {
  const url = $("corpusUrlInput").value.trim();
  if (!url) return;
  $("corpusFeedback").textContent = "正在从开源链接下载并导入...";
  try {
    const res = await apiFetch("/api/corpus/sync-url", { method: "POST", json: { url } });
    $("corpusFeedback").textContent = `✅ 成功同步 ${res.imported_topics} 个话题，当前总计 ${res.stats.total_questions} 道题！`;
    loadCorpusStats();
    loadTopics();
    refreshStatus();
  } catch (err) {
    $("corpusFeedback").textContent = `❌ 同步失败: ${err.message}`;
  }
}

// ============================================================================
// Global Inline Handlers
// ============================================================================
window._openSession = openExistingSession;
window._goTodayReplay = () => {
  $("appShell").classList.remove("casual-popup");
  state.selectedReplayDate = "";
  switchView("replay");
};
window._replayDate = (d) => {
  state.selectedReplayDate = d;
  switchView("replay");
};
window._playReplaySequence = playReplaySequence;
window._backfillBest = async (sessionId) => {
  try {
    showToast("正在生成本场每轮最佳答案...");
    const res = await apiFetch(`/api/sessions/${sessionId}/best-answers`, { method: "POST" });
    showToast(`已补全 ${res.updated_count} 轮最佳答案`);
    loadReplayView(state.selectedReplayDate);
  } catch (err) {
    showToast(`补全失败: ${err.message}`);
  }
};
window._deleteSession = async (id) => {
  if (!confirm("确定删除这场练习记录吗？")) return;
  await apiFetch(`/api/sessions/${id}`, { method: "DELETE" });
  loadAnalytics();
  loadRecentSessions();
  showToast("已删除记录");
};
window._toggleVocab = async (id, mastered) => {
  await apiFetch(`/api/vocabulary/${id}`, { method: "PATCH", json: { mastered } });
  loadVocabulary();
};
window._deleteVocab = async (id) => {
  await apiFetch(`/api/vocabulary/${id}`, { method: "DELETE" });
  loadVocabulary();
};
window._speakExpr = (expr) => speakText(expr);

// ============================================================================
// Bootstrap
// ============================================================================
function init() {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  document.querySelectorAll(".mode-card").forEach((card) => {
    card.addEventListener("click", () => {
      document.querySelectorAll(".mode-card").forEach((c) => c.classList.remove("active"));
      card.classList.add("active");
      state.selectedMode = card.dataset.mode;
    });
  });

  $("startSessionBtn").addEventListener("click", () => startNewSession());
  $("newPracticeQuickBtn").addEventListener("click", () => {
    switchView("practice");
    $("sessionWorkspace").classList.add("hidden");
    $("setupPanel").classList.remove("hidden");
  });
  $("backToSetupBtn").addEventListener("click", () => {
    $("appShell").classList.remove("casual-popup");
    $("sessionWorkspace").classList.add("hidden");
    $("setupPanel").classList.remove("hidden");
  });
  $("openTodayReplayBtn").addEventListener("click", () => window._goTodayReplay());

  document.querySelectorAll(".part-pill").forEach((pill) => {
    pill.addEventListener("click", () => switchPart(parseInt(pill.dataset.part, 10)));
  });

  $("sendAnswerBtn").addEventListener("click", sendAnswer);
  $("answerInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendAnswer();
    }
  });

  $("micBtn").addEventListener("click", toggleRecording);
  $("evaluateBtn").addEventListener("click", evaluateCurrentSession);

  $("prepTimerBtn").addEventListener("click", () => startCountdown(60, "1 分钟准备倒计时"));
  $("speakTimerBtn").addEventListener("click", () => startCountdown(120, "2 分钟独白倒计时"));
  $("resetTimerBtn").addEventListener("click", () => {
    clearInterval(state.timerInterval);
    state.timerRemaining = 60;
    updateTimerDisplay();
  });

  $("replayDatePicker").addEventListener("change", (e) => {
    if (e.target.value) loadReplayView(e.target.value);
  });
  $("stopReplayAudioBtn").addEventListener("click", stopReplayAudio);

  $("refreshAnalyticsBtn").addEventListener("click", loadAnalytics);
  $("onlyUnmasteredCheck").addEventListener("change", loadVocabulary);
  $("addVocabBtn").addEventListener("click", addVocabulary);

  $("saveConfigBtn").addEventListener("click", saveConfig);
  $("testConfigBtn").addEventListener("click", testConfig);
  $("saveDesktopBtn").addEventListener("click", saveDesktopSettings);
  document.querySelectorAll(".hotkey-preset").forEach((b) => {
    b.addEventListener("click", () => {
      $("cfgHotkey").value = b.dataset.hotkey;
    });
  });

  $("pickFolderBtn").addEventListener("click", pickStorageFolder);
  $("applyStorageBtn").addEventListener("click", applyStorageDir);
  $("openFolderBtn").addEventListener("click", openStorageFolder);
  $("uploadCorpusBtn").addEventListener("click", uploadCorpusFile);
  $("syncCorpusUrlBtn").addEventListener("click", syncCorpusFromUrl);

  refreshStatus();
  loadTopics();
  loadRecentSessions();
  setInterval(refreshStatus, 30000);

  // Check URL query parameters: /?casual=1 (triggered by global hotkey!) or /?view=settings
  const params = new URLSearchParams(window.location.search);
  if (params.get("casual") === "1") {
    $("appShell").classList.add("casual-popup");
    startNewSession("casual");
  } else if (params.get("view")) {
    switchView(params.get("view"));
  }
}

document.addEventListener("DOMContentLoaded", init);
