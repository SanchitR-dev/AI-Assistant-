(() => {
  // Elements
  const rimuButton = document.getElementById('rimu-button')
  const chat = document.getElementById('rimu-chat')
  const closeBtn = document.getElementById('close-btn')
  const sendBtn = document.getElementById('send-btn')
  const msgInput = document.getElementById('message-input')
  const chatBody = document.getElementById('chat-body')
  const modeSelect = document.getElementById('mode-select')
  const examBadge = document.getElementById('exam-badge')
  const examProgress = document.getElementById('exam-progress')
  const mathBadge = document.getElementById('math-badge')
  const examControls = document.getElementById('exam-controls')
  const examTopic = document.getElementById('exam-topic')
  const startExamBtn = document.getElementById('start-exam-btn')
  const stopExamBtn = document.getElementById('stop-exam-btn')
  const wakeWordInput = document.getElementById('wake-word')
  const autoSendInput = document.getElementById('auto-send')
  const wakeWordTip = document.getElementById('wake-word-tip')
  const autoSendTip = document.getElementById('auto-send-tip')
  const ttsToggle = document.getElementById('tts-toggle')
  const avatarEmojiInput = document.getElementById('avatar-emoji')
  const rimuIcon = document.getElementById('rimu-icon')
  const listeningIndicator = document.getElementById('listening-indicator')
  const autoStartListening = document.getElementById('auto-start-listening')

  function scrollToBottom(){ chatBody.scrollTop = chatBody.scrollHeight }

  function createMsgNode(text, who='rimu', corrections=null){
    const wrap = document.createElement('div')
    wrap.className = 'msg ' + (who === 'user' ? 'user' : 'rimu')
    const bubble = document.createElement('div')
  bubble.className = 'bubble'
    bubble.innerText = text
    wrap.appendChild(bubble)
    if (corrections){
      const c = document.createElement('div')
      c.className = 'corrections'
      c.innerText = corrections
      wrap.appendChild(c)
    }
    return wrap
  }

  rimuButton.addEventListener('click', () => {
    const isHidden = chat.hasAttribute('hidden')
    if (isHidden) {
      chat.removeAttribute('hidden')
      chat.removeAttribute('inert')
      scrollToBottom()
    } else {
      chat.setAttribute('hidden', '')
      chat.setAttribute('inert', '')
    }
  })

  closeBtn.addEventListener('click', () => {
    chat.setAttribute('hidden', '')
    chat.setAttribute('inert', '')
  })

  modeSelect.addEventListener('change', () => {
    if (modeSelect.value === 'exam'){
      examControls.classList.remove('hidden')
    } else {
      examControls.classList.add('hidden')
    }
  })

  startExamBtn.addEventListener('click', async () => {
    const topic = examTopic.value || 'general'
    msgInput.value = `take my exam on topic of ${topic}`
    await sendMessage()
  })

  stopExamBtn.addEventListener('click', async () => {
    msgInput.value = 'stop exam'
    await sendMessage()
  })

  sendBtn.addEventListener('click', sendMessage)
  msgInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey){ e.preventDefault(); sendMessage() }
  })

  let enableVoice = true
  const loadingEl = document.getElementById('loading')

  let sttPausedForSend = false
  let lastSentText = ''
  let sending = false
  async function sendMessage(){
    if (sending) return
    const text = msgInput.value.trim()
    if (!text) return
    // Prevent accidental duplicate sends from STT auto-send
    if (text && lastSentText && text === lastSentText) {
      // ignore duplicates within 2 seconds
      // simple debounce: clear after timeout
      setTimeout(() => { if (lastSentText === text) lastSentText = '' }, 2000)
      return
    }
    lastSentText = text
  appendUser(text)
    msgInput.value = ''

    // show loading
    loadingEl.classList.remove('hidden')
    appendRimu('Rimu is thinking...')

    // Pause STT while sending to avoid capturing TTS or our own prompts
    if (recognition && sttOn) {
      try { recognition.stop(); sttPausedForSend = true; recognizing = false } catch(e) {}
    }
  // mark sending and disable send button
  sending = true
  try { if (sendBtn) { sendBtn.disabled = true; sendBtn.classList.add('disabled') } } catch(e) {}

    try{
  const resp = await fetch('/chat', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({message: text, mode: (modeSelect?.value || 'daily')})
      })
  const data = await resp.json()
  // hide loading and remove placeholder
      loadingEl.classList.add('hidden')
      removeLastRimuPlaceholder()

      if (data.error){
        appendRimu('Error: ' + (data.error || 'Unknown'))
        console.error(data)
        return
      }

      // show corrections (if any)
      if (data.corrections){
        appendRimu('Correction: ' + data.corrections)
      }

      const reply = data.reply || 'No reply.'
      appendRimu(reply)

      // exam badge handling
      if (data.exam && data.exam.mode === 'exam'){
        const qn = data.exam.questionNo || 0
        const total = data.exam.total || 0
        examProgress.textContent = `${qn}/${total}`
        examBadge.classList.remove('hidden')
        if (data.exam.status === 'complete'){
          // hide after a short delay on completion
          setTimeout(() => examBadge.classList.add('hidden'), 2000)
        }
      }

      // math badge handling
      if (data.math){
        mathBadge?.classList.remove('hidden')
        setTimeout(() => mathBadge?.classList.add('hidden'), 2000)
      }

      // speak reply if enabled
      if (enableVoice){ speakText(reply) }
  }catch(err){
      loadingEl.classList.add('hidden')
      removeLastRimuPlaceholder()
      appendRimu('Error contacting server. See console for details.')
      console.error(err)
  }
    // Resume STT if it was paused for send and not currently speaking
    if (recognition && sttOn) {
      if (!speaking) { safeStartRecognition() }
      sttPausedForSend = false
    }
  // clear sending and re-enable button
  sending = false
  try { if (sendBtn) { sendBtn.disabled = false; sendBtn.classList.remove('disabled') } } catch(e) {}
  }

  function appendUser(text){
    const node = createMsgNode(text, 'user')
    chatBody.appendChild(node)
    scrollToBottom()
  }

  function appendRimu(text, corrections=null){
    const node = createMsgNode(text, 'rimu', corrections)
    chatBody.appendChild(node)
    scrollToBottom()
  }

  function removeLastRimuPlaceholder(){
    // Prefer removing explicit placeholder nodes
    const placeholders = chatBody.querySelectorAll('.msg.rimu.placeholder')
    if (placeholders.length) { placeholders[placeholders.length - 1].remove(); return }
    // Fallback: remove last Rimu message if it matches our placeholder text
    const msgs = chatBody.querySelectorAll('.msg.rimu')
    if (msgs.length){ const last = msgs[msgs.length-1]; if (last.innerText.trim().includes('Rimu is thinking')) last.remove() }
  }

  // STT using Web Speech API
  const sttBtn = document.getElementById('stt-btn')
  let recognition = null
  let voices = []
  let sttOn = false
  let speaking = false
  let sttBuffer = ''
  let recognizing = false
  if ('webkitSpeechRecognition' in window || 'SpeechRecognition' in window){
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition
    recognition = new SR()
    recognition.lang = 'en-US'
    recognition.interimResults = false
    recognition.continuous = true
  recognition.onresult = (e) => onSpeechResult(e)
  recognition.onstart = () => { recognizing = true }
  recognition.onend = () => { recognizing = false; if (sttOn && !speaking && !sttPausedForSend) safeStartRecognition() }
  recognition.onerror = () => { recognizing = false; if (sttOn && !speaking && !sttPausedForSend) setTimeout(() => { safeStartRecognition() }, 500) }
  } else { sttBtn.disabled = true }

  function safeStartRecognition(){
    if (!recognition) return
    if (recognizing || speaking || sttPausedForSend) return
    try { recognition.start(); recognizing = true } catch(e) { /* ignore */ }
  }

  sttBtn.addEventListener('click', () => {
    if (!recognition) return
    sttOn = !sttOn
    sttBtn.style.opacity = sttOn ? '1' : '0.5'
    showListening(sttOn)
    if (sttOn){
      playChime()
      safeStartRecognition()
    } else {
      try{ recognition.stop(); recognizing = false }catch(e){ console.warn(e) }
    }
  })

  // Wake word + auto-send logic
  function getWakeWord(){ return (wakeWordInput?.value || 'hey rimu').trim().toLowerCase() }
  function getAutoSend(){ return (autoSendInput?.value || 'send it').trim().toLowerCase() }
  function escapeRegExp(s){ return (s||'').replace(/[.*+?^${}()|[\]\\]/g, '\\$&') }
  function onSpeechResult(e){
    // Use only the latest result chunk to avoid duplications
    let i = e.resultIndex
    let t = ''
    for (let idx = i; idx < e.results.length; idx++) {
      t += e.results[idx][0].transcript
    }
    t = (t || '').trim()
    if (!t) return

    const ww = getWakeWord()
    const as = getAutoSend()
    const lower = t.toLowerCase()

    // Wake word handling: if present, open chat and strip it from buffer
    if (lower.includes(ww)){
      chat.removeAttribute('hidden'); chat.removeAttribute('inert')
      msgInput.focus()
      const cleaned = t.replace(new RegExp(`^\\n?\\s*${escapeRegExp(ww)}[,:]?\\s*`, 'i'), '').trim()
      sttBuffer = cleaned
      msgInput.value = sttBuffer
    } else {
      // Accumulate dictated text without reusing old results
      sttBuffer = t
      msgInput.value = sttBuffer
    }
    // Auto-send if keyword present at the end
    if (lower.endsWith(as) || new RegExp(`\\s+${escapeRegExp(as)}$`, 'i').test(lower)){
      const cleanedSend = t.replace(new RegExp(`${escapeRegExp(as)}[.!?\\s]*$`, 'i'), '').trim()
      if (cleanedSend && cleanedSend !== lastSentText){
        msgInput.value = cleanedSend
        lastSentText = cleanedSend
        sendMessage()
      }
    }
  }

  function updateTips(){
    if (wakeWordTip && wakeWordInput) wakeWordTip.textContent = capitalize(wakeWordInput.value || 'Hey Rimu')
    if (autoSendTip && autoSendInput) autoSendTip.textContent = autoSendInput.value || 'send it'
  }
  function capitalize(s){ return s ? s[0].toUpperCase() + s.slice(1) : s }
  function saveSettings(){
    try{
      localStorage.setItem('rimu_wake_word', (wakeWordInput?.value||''))
      localStorage.setItem('rimu_auto_send', (autoSendInput?.value||''))
      localStorage.setItem('rimu_avatar_emoji', (avatarEmojiInput?.value||''))
      localStorage.setItem('rimu_tts_on', enableVoice ? '1' : '0')
    }catch(e){}
  }
  function loadSettings(){
    try{
      const ww = localStorage.getItem('rimu_wake_word'); if (ww && wakeWordInput){ wakeWordInput.value = ww }
      const as = localStorage.getItem('rimu_auto_send'); if (as && autoSendInput){ autoSendInput.value = as }
      const ae = localStorage.getItem('rimu_avatar_emoji'); if (ae && avatarEmojiInput){ avatarEmojiInput.value = ae; if (rimuIcon) rimuIcon.textContent = ae }
      const tts = localStorage.getItem('rimu_tts_on'); if (tts !== null){ enableVoice = tts === '1'; if (ttsToggle) ttsToggle.style.opacity = enableVoice ? '1' : '0.4' }
    }catch(e){}
  }
  if (wakeWordInput) wakeWordInput.addEventListener('input', () => { updateTips(); saveSettings() })
  if (autoSendInput) autoSendInput.addEventListener('input', () => { updateTips(); saveSettings() })
  if (avatarEmojiInput) avatarEmojiInput.addEventListener('input', () => { saveSettings() })
  // Ensure footer settings are visible if present
  const footer = document.getElementById('footer-settings'); if (footer){ footer.style.display = 'flex' }
  loadSettings()
  updateTips()

  // Avatar emoji override for button
  if (avatarEmojiInput && rimuIcon){
    avatarEmojiInput.addEventListener('input', () => {
      const v = (avatarEmojiInput.value || '🌀').slice(0,2)
      rimuIcon.textContent = v
    })
  }

  // TTS speak with female/deep voice preference
  // Remove emojis and parenthetical emoji descriptions to prevent TTS reading them aloud
  function sanitizeForTTS(text){
    let s = text || ''
    // Remove most emoji glyphs and variation selectors
    s = s.replace(/[\u{1F1E6}-\u{1F1FF}\u{1F200}-\u{1F6FF}\u{1F700}-\u{1FAFF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}\u{FE0F}\u{1F3FB}-\u{1F3FF}]/gu, '')
    // Remove common shortcodes like :smile:
    s = s.replace(/:[a-z_]+:/gi, '')
    // Remove simple parenthetical descriptions like (smiling face)
    s = s.replace(/\(([a-z\s]{1,40})\)/gi, '')
    // Collapse whitespace
    s = s.replace(/\s{2,}/g, ' ').trim()
    return s
  }

  function pickVoiceFor(text){
    const all = voices
    const isJa = /[\u3040-\u30FF\u4E00-\u9FFF]/.test(text)
    const isHi = /[\u0900-\u097F]/.test(text)
    const preferNames = isJa
      ? ['Kyoko','Google 日本語','Microsoft Haruka','Ichiro']
      : isHi
        ? ['Microsoft Heera','Google हिन्दी']
        : ['Samantha','Google UK English Female','Microsoft Zira','Moira']
    const langPref = isJa ? ['ja-JP'] : isHi ? ['hi-IN','hi'] : ['en-US','en-GB','en']
    // First try preferred names
    for (const name of preferNames){
      const v = all.find(v => (v.name||'').toLowerCase().includes(name.toLowerCase()))
      if (v) return v
    }
    // Then try language
    for (const lp of langPref){
      const v = all.find(v => (v.lang||'').toLowerCase().startsWith(lp.toLowerCase()))
      if (v) return v
    }
    // Fallback
    return all[0] || null
  }

  function speakText(text){
    if (!('speechSynthesis' in window)) return
    const toSpeak = sanitizeForTTS(text) || text
    const utter = new SpeechSynthesisUtterance(toSpeak)
    const v = pickVoiceFor(text)
    if (v){ utter.voice = v; utter.lang = v.lang || utter.lang }
    // Slightly lower pitch for a deeper feel if not Japanese female
    utter.pitch = /ja/i.test(utter.lang||'') ? 1.0 : 0.9
    utter.rate = 1.0
    speechSynthesis.cancel();
    // Pause STT while speaking to avoid feedback
    speaking = true
  try { if (recognition && sttOn) { recognition.stop(); recognizing = false } } catch(e) {}
    utter.onend = () => {
      speaking = false
      // Resume STT if user had it on and it wasn't intentionally turned off
      if (recognition && sttOn) {
        safeStartRecognition()
      }
    }
    utter.onstart = () => { speaking = true }
    speechSynthesis.speak(utter)
  }

  function loadVoices(){ voices = speechSynthesis.getVoices() || [] }
  if ('speechSynthesis' in window){
    loadVoices(); window.speechSynthesis.onvoiceschanged = loadVoices
  }

  ttsToggle.addEventListener('click', () => { enableVoice = !enableVoice; ttsToggle.style.opacity = enableVoice ? '1' : '0.4'; saveSettings() })

  // welcome message (partner tone)
  appendRimu('I am your partner.')
  // Mark last Rimu node as placeholder when adding thinking message
  const _origAppendRimu = appendRimu
  appendRimu = function(text, corrections=null){
    const node = createMsgNode(text, 'rimu', corrections)
    if (text && text.includes('Rimu is thinking')) node.classList.add('placeholder')
    chatBody.appendChild(node)
    scrollToBottom()
  }
  // --- Listening indicator helpers ---
  function showListening(on){ if (!listeningIndicator) return; if (on) listeningIndicator.classList.remove('hidden'); else listeningIndicator.classList.add('hidden') }
  // Wake chime
  let audioCtx = null
  function playChime(){
    try{
      audioCtx = audioCtx || new (window.AudioContext||window.webkitAudioContext)()
      const o = audioCtx.createOscillator()
      const g = audioCtx.createGain()
      o.connect(g); g.connect(audioCtx.destination)
      o.type = 'sine'; o.frequency.value = 880
      g.gain.setValueAtTime(0.0001, audioCtx.currentTime)
      g.gain.exponentialRampToValueAtTime(0.06, audioCtx.currentTime + 0.02)
      g.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 0.25)
      o.start(); o.stop(audioCtx.currentTime + 0.28)
    }catch(e){}
  }

  // Auto-start listening
  function restoreAutoStart(){
    try{ const v = localStorage.getItem('rimu_auto_start'); if (v && autoStartListening){ autoStartListening.checked = v === '1' } }catch(e){}
  }
  function saveAutoStart(){ try{ localStorage.setItem('rimu_auto_start', autoStartListening?.checked ? '1' : '0') }catch(e){} }
  if (autoStartListening){
    restoreAutoStart()
    autoStartListening.addEventListener('change', () => { saveAutoStart(); if (autoStartListening.checked && !sttOn && recognition){ sttBtn.click() } })
    // if enabled, activate listening on load
    if (autoStartListening.checked && recognition && !sttOn){ sttBtn.click() }
  }

  // If user opens the chat and auto-start is enabled, ensure listening starts
  rimuButton?.addEventListener('click', () => {
    const isHidden = chat.hasAttribute('hidden')
    // when opening
    if (isHidden === true) return
    if (autoStartListening?.checked && recognition && !sttOn){
      try { sttBtn.click() } catch(e) {}
    }
  })

  // Render assistant emoji next to Rimu bubbles
  const assistantEmoji = '✨'
  const observer = new MutationObserver((mutations) => {
    mutations.forEach(m => {
      m.addedNodes.forEach(node => {
        if (!(node instanceof HTMLElement)) return
        if (node.matches('.msg.rimu .bubble')){
          if (!node.classList.contains('with-emoji')){
            node.classList.add('with-emoji')
            const span = document.createElement('span')
            span.className = 'assistant-emoji'
            span.textContent = assistantEmoji
            node.prepend(span)
          }
        }
      })
    })
  })
  observer.observe(chatBody, { childList: true, subtree: true })

  // (Optional) Seeded MCQ hint texts the user can paste, depending on topic
  // Example usage idea: if user types 'business', suggest 'Ask MCQs on business: 1) ...' — kept as comments for now.
  // const mcqSeeds = {
  //   business: [
  //     'Give a 5-question MCQ test on basics of business (management, marketing, finance).',
  //     'Focus on business models and market analysis (MCQs)'
  //   ],
  //   python: [
  //     'Create 5 MCQs on Python basics (data types, loops, functions).'
  //   ]
  // }
})();
