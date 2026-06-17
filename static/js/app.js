// FaceGuard Pro frontend helpers
// Handles clock, recognition toast, success/error sound, and voice greeting.

function updateGlobalClock() {
    const el = document.getElementById('global-clock');
    if (el) el.textContent = new Date().toLocaleTimeString('en-GB');
}
setInterval(updateGlobalClock, 1000);
updateGlobalClock();

const AudioCtx = window.AudioContext || window.webkitAudioContext;
let audioCtx = null;

function ensureAudio() {
    try {
        if (!audioCtx) audioCtx = new AudioCtx();
        if (audioCtx.state === 'suspended') audioCtx.resume();
    } catch (e) {
        console.warn('Audio context not available:', e);
    }
}

function speak(text) {
    if (!window.speechSynthesis || !text) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.rate = 0.92;
    utterance.pitch = 1.02;
    utterance.volume = 0.95;
    window.speechSynthesis.speak(utterance);
}

function playToneSequence(frequencies, type = 'sine') {
    ensureAudio();
    if (!audioCtx) return;

    const startTime = audioCtx.currentTime;
    frequencies.forEach((freq, index) => {
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        const noteStart = startTime + index * 0.14;

        osc.connect(gain);
        gain.connect(audioCtx.destination);
        osc.type = type;
        osc.frequency.setValueAtTime(freq, noteStart);
        gain.gain.setValueAtTime(0.001, noteStart);
        gain.gain.exponentialRampToValueAtTime(0.32, noteStart + 0.03);
        gain.gain.exponentialRampToValueAtTime(0.001, noteStart + 0.38);
        osc.start(noteStart);
        osc.stop(noteStart + 0.45);
    });
}

function playVerifiedSound(text) {
    playToneSequence([523.25, 783.99], 'sine');
    speak(text || 'Verified');
}

function playUnknownSound() {
    ensureAudio();
    if (audioCtx) {
        const t = audioCtx.currentTime;
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        osc.connect(gain);
        gain.connect(audioCtx.destination);
        osc.type = 'sawtooth';
        osc.frequency.setValueAtTime(330, t);
        osc.frequency.linearRampToValueAtTime(210, t + 0.42);
        gain.gain.setValueAtTime(0.26, t);
        gain.gain.exponentialRampToValueAtTime(0.001, t + 0.55);
        osc.start(t);
        osc.stop(t + 0.6);
    }
    speak('Unable to recognise');
}

function showToast(state) {
    if (!state || state.status === 'idle') return;
    const toast = document.getElementById('recog-toast');
    const title = document.getElementById('toast-title');
    const sub = document.getElementById('toast-sub');
    if (!toast || !title || !sub) return;

    toast.style.display = 'block';
    toast.className = '';
    void toast.offsetWidth;

    if (state.status === 'verified') {
        toast.classList.add('toast-verified');
        title.innerHTML = `<span style="color:var(--green)"><i class="bi bi-check-circle-fill"></i> ${state.greeting || 'Verified'}</span>`;
        sub.textContent = `${state.emp_id} · ${state.department || 'General'} · ${state.timestamp}`;
        playVerifiedSound(state.greeting);
    } else if (state.status === 'unknown') {
        toast.classList.add('toast-unknown');
        title.innerHTML = `<span style="color:var(--red)"><i class="bi bi-x-circle-fill"></i> Unable to recognise</span>`;
        sub.textContent = `Unregistered face detected · ${state.timestamp}`;
        playUnknownSound();
    }

    clearTimeout(window._toastTimer);
    window._toastTimer = setTimeout(() => {
        toast.style.display = 'none';
    }, 5000);
}

function startRecognitionEvents() {
    if (window._recognitionEventsStarted) return;
    window._recognitionEventsStarted = true;

    let lastSeq = -1;
    const evt = new EventSource('/recognition_events');

    evt.onmessage = (event) => {
        try {
            const state = JSON.parse(event.data);
            if ((state.seq || 0) !== lastSeq) {
                lastSeq = state.seq || 0;
                showToast(state);
            }
        } catch (err) {
            console.warn('Recognition event parse failed:', err);
        }
    };

    evt.onerror = () => console.warn('Recognition event stream reconnecting...');
}

function enableSoundNow() {
    ensureAudio();
    speak('Sound enabled');
}
