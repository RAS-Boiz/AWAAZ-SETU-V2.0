"use client";

import Link from "next/link";
import dynamic from "next/dynamic";
import { useCallback, useRef, useState } from "react";
import { confirmationAnswer, correctedPlace, injuryAnswer, injuryQuestionAnswer } from "./answers";
import ComplaintLocation from "./complaint-location";
import { createTurnRecorderTiming } from "./recording";

const TicketMap = dynamic(() => import("../ticket-map"), { ssr: false });

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const SPEECH_AI_URL = process.env.NEXT_PUBLIC_SPEECH_AI_URL ?? "http://localhost:8200";
const speechHeaders: Record<string, string> = SPEECH_AI_URL === "/api/shared-speech"
  ? { "X-Awaaz-Shared-Speech": "1" }
  : {};
const languages = [
  { code: "hi-IN", label: "हिन्दी", hello: "नमस्ते। अपनी समस्या बताइए।", place: "यह समस्या कहाँ है? कृपया जगह या नज़दीकी पहचान बताइए।", injury: "क्या इस समस्या से किसी को चोट लगी है? हाँ या नहीं बताइए।", confirm: "मैं आपकी शिकायत दोहरा रहा हूँ। क्या यह सही है? हाँ या नहीं बोलिए।", correction: "ठीक है, कृपया समस्या फिर से बताइए।", registered: (id: string) => `आपकी शिकायत दर्ज हो गई है। टिकट नंबर ${id}।`, readback: (issue: string, place: string, injury: string, id: string) => `आपकी शिकायत: ${issue}। जगह: ${place}। चोट की जानकारी: ${injury === "yes" ? "हाँ" : injury === "no" ? "नहीं" : injury}। टिकट नंबर ${id}।` },
  { code: "en-IN", label: "English", hello: "Hello. Please describe the civic problem.", place: "Where is this problem? Tell me the area or a nearby landmark.", injury: "Has anyone been injured because of this problem? Please say yes or no.", confirm: "Here is your complaint. Is this correct? Please say yes or no.", correction: "Okay. Please describe the problem again.", registered: (id: string) => `Your complaint is registered. Ticket number ${id}.`, readback: (issue: string, place: string, injury: string, id: string) => `Your complaint is ${issue}. Location: ${place}. Injury reported: ${injury}. Ticket number ${id}.` },
  { code: "te-IN", label: "తెలుగు", hello: "నమస్కారం. మీ సమస్యను చెప్పండి.", place: "ఈ సమస్య ఎక్కడ ఉంది? దగ్గరలోని గుర్తింపు ఉన్న ప్రదేశం చెప్పండి.", injury: "ఈ సమస్య వల్ల ఎవరికైనా గాయమైందా? అవును లేదా కాదు అని చెప్పండి.", confirm: "మీ ఫిర్యాదును మళ్లీ చెబుతున్నాను. ఇది సరైనదేనా? అవును లేదా కాదు అని చెప్పండి.", correction: "సరే. సమస్యను మళ్లీ చెప్పండి.", registered: (id: string) => `మీ ఫిర్యాదు నమోదు చేయబడింది. టికెట్ నంబర్ ${id}.`, readback: (issue: string, place: string, injury: string, id: string) => `మీ ఫిర్యాదు: ${issue}. స్థలం: ${place}. గాయం గురించి: ${injury === "yes" ? "అవును" : injury === "no" ? "కాదు" : injury}. టికెట్ నంబర్ ${id}.` },
  { code: "ta-IN", label: "தமிழ்", hello: "வணக்கம். உங்கள் பிரச்சனையைச் சொல்லுங்கள்.", place: "இந்த பிரச்சனை எங்கே உள்ளது? அருகிலுள்ள இடத்தைச் சொல்லுங்கள்.", injury: "இந்த பிரச்சனையால் யாருக்காவது காயம் ஏற்பட்டதா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.", confirm: "உங்கள் புகாரை மீண்டும் சொல்கிறேன். இது சரியா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.", correction: "சரி. பிரச்சனையை மீண்டும் சொல்லுங்கள்.", registered: (id: string) => `உங்கள் புகார் பதிவு செய்யப்பட்டது. டிக்கெட் எண் ${id}.`, readback: (issue: string, place: string, injury: string, id: string) => `உங்கள் புகார்: ${issue}. இடம்: ${place}. காயம் குறித்த தகவல்: ${injury === "yes" ? "ஆம்" : injury === "no" ? "இல்லை" : injury}. டிக்கெட் எண் ${id}.` },
  { code: "bn-IN", label: "বাংলা", hello: "নমস্কার। আপনার সমস্যাটি বলুন।", place: "সমস্যাটি কোথায়? কাছের কোনো পরিচিত জায়গার নাম বলুন।", injury: "এই সমস্যায় কেউ কি আহত হয়েছেন? হ্যাঁ বা না বলুন।", confirm: "আপনার অভিযোগটি আবার বলছি। এটি কি ঠিক? হ্যাঁ বা না বলুন।", correction: "ঠিক আছে। সমস্যাটি আবার বলুন।", registered: (id: string) => `আপনার অভিযোগ নথিভুক্ত হয়েছে। টিকিট নম্বর ${id}।`, readback: (issue: string, place: string, injury: string, id: string) => `আপনার অভিযোগ: ${issue}। স্থান: ${place}। আঘাতের তথ্য: ${injury === "yes" ? "হ্যাঁ" : injury === "no" ? "না" : injury}। টিকিট নম্বর ${id}।` },
  { code: "mr-IN", label: "मराठी", hello: "नमस्कार. तुमची समस्या सांगा.", place: "ही समस्या कुठे आहे? जवळची ओळखीची जागा सांगा.", injury: "या समस्येमुळे कोणाला दुखापत झाली आहे का? हो किंवा नाही सांगा.", confirm: "तुमची तक्रार पुन्हा सांगतो. हे बरोबर आहे का? हो किंवा नाही सांगा.", correction: "ठीक आहे. समस्या पुन्हा सांगा.", registered: (id: string) => `तुमची तक्रार नोंदवली आहे. तिकीट क्रमांक ${id}.`, readback: (issue: string, place: string, injury: string, id: string) => `तुमची तक्रार: ${issue}. ठिकाण: ${place}. दुखापतीची माहिती: ${injury === "yes" ? "हो" : injury === "no" ? "नाही" : injury}. तिकीट क्रमांक ${id}.` },
];
type Language = (typeof languages)[number];
type Category = "pothole" | "water" | "garbage" | "streetlight" | "drain" | "other";
type Phase = "idle" | "listening" | "transcribing" | "review" | "submitting" | "done" | "error";
type Step = "issue" | "place" | "injury" | "confirm";
type ChatLine = { role: "agent" | "citizen"; text: string };

function detectCategory(text: string): Category {
  const value = text.toLocaleLowerCase();
  const rules: [Category, string[]][] = [
    ["pothole", ["pothole", "road", "गड्ढा", "सड़क", "குழி", "சாலை", "রাস্তা", "গর্ত", "గుంత", "రోడ్డు"]],
    ["water", ["water", "tap", "पानी", "नल", "தண்ணீர்", "குடிநீர்", "পানি", "জল", "నీరు", "తాగునీరు", "కుళాయి"]],
    ["garbage", ["garbage", "trash", "कचरा", "குப்பை", "আবর্জনা", "ময়লা", "చెత్త"]],
    ["streetlight", ["streetlight", "street light", "light", "बत्ती", "விளக்கு", "বাতি", "వీధి దీపం"]],
    ["drain", ["drain", "sewage", "नाली", "கழிவுநீர்", "নর্দমা", "మురుగు", "కాలువ"]],
  ];
  return rules.find(([, words]) => words.some((word) => value.includes(word)))?.[0] ?? "other";
}

const summaryLabels: Record<string, [string, string, string, string, string]> = {
  "en-IN": ["Issue", "Location", "Injury reported", "Yes", "No"],
  "hi-IN": ["समस्या", "जगह", "चोट", "हाँ", "नहीं"],
  "te-IN": ["సమస్య", "స్థలం", "గాయం", "అవును", "కాదు"],
  "ta-IN": ["பிரச்சனை", "இடம்", "காயம்", "ஆம்", "இல்லை"],
  "bn-IN": ["সমস্যা", "স্থান", "আঘাত", "হ্যাঁ", "না"],
  "mr-IN": ["समस्या", "ठिकाण", "दुखापत", "हो", "नाही"],
};

export default function CitizenCall() {
  const [language, setLanguage] = useState<Language>(languages[0]);
  const [autoDetectLanguage, setAutoDetectLanguage] = useState(true);
  const [phase, setPhase] = useState<Phase>("idle");
  const [recording, setRecording] = useState(false);
  const [step, setStep] = useState<Step>("issue");
  const [issue, setIssue] = useState("");
  const [place, setPlace] = useState("");
  const [injury, setInjury] = useState("");
  const [lines, setLines] = useState<ChatLine[]>([]);
  const [message, setMessage] = useState("Start a voice report to talk with the agent.");
  const [ticketNumber, setTicketNumber] = useState("");
  const [ticketId, setTicketId] = useState("");
  const recorder = useRef<MediaRecorder | null>(null);
  const activeStream = useRef<MediaStream | null>(null);
  const stopRecording = useRef<(() => void) | null>(null);
  const stepRef = useRef<Step>("issue");
  const issueRef = useRef("");
  const placeRef = useRef("");
  const positionRef = useRef<{
    lat: number;
    lng: number;
    location_source: "gps" | "map_pin";
    accuracy_m?: number;
  } | null>(null);
  const locationRequest = useRef(0);
  const [locationStatus, setLocationStatus] = useState<"idle" | "loading" | "attached" | "unavailable">("idle");
  const [showPicker, setShowPicker] = useState(false);
  const [selectedPin, setSelectedPin] = useState<{ lat: number; lng: number } | null>(null);

  const choosePin = useCallback((lat: number, lng: number) => {
    setSelectedPin({ lat, lng: ((lng + 180) % 360 + 360) % 360 - 180 });
  }, []);

  const clearLocation = useCallback(() => {
    locationRequest.current++;
    positionRef.current = null;
    setLocationStatus("idle");
    setSelectedPin(null);
    setShowPicker(false);
  }, []);

  const attachLocation = () => {
    if (!navigator.geolocation) {
      setLocationStatus("unavailable");
      return;
    }
    const request = ++locationRequest.current;
    setLocationStatus("loading");
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        if (request !== locationRequest.current) return;
        positionRef.current = {
          lat: coords.latitude,
          lng: coords.longitude,
          accuracy_m: coords.accuracy,
          location_source: "gps",
        };
        setLocationStatus("attached");
      },
      () => {
        if (request === locationRequest.current) setLocationStatus("unavailable");
      },
      { enableHighAccuracy: true, timeout: 8000 },
    );
  };
  const injuryRef = useRef("");
  const sessionRef = useRef("");
  const languageRef = useRef<Language>(languages[0]);
  const autoDetectRef = useRef(true);
  const listenRef = useRef<(prompt: string) => void>(() => undefined);
  const submitRef = useRef<() => Promise<void>>(async () => undefined);
  const submittedRef = useRef(false);

  const readSummary = useCallback(() => {
    if (!issueRef.current.trim() || !placeRef.current.trim() || !injuryRef.current) {
      setPhase("review");
      return;
    }
    const current = languageRef.current;
    const [issueLabel, placeLabel, injuryLabel, yes, no] = summaryLabels[current.code];
    const injuryAnswer = injuryRef.current === "yes" ? yes : no;
    const sentence = (value: string) => value.replace(/[.!?।]+$/u, "");
    stepRef.current = "confirm";
    setStep("confirm");
    listenRef.current(
      `${issueLabel}: ${sentence(issueRef.current)}. ${placeLabel}: ${sentence(placeRef.current)}. ` +
      `${injuryLabel}: ${injuryAnswer}. ${current.confirm}`,
    );
  }, []);

  const speak = useCallback((text: string, after?: () => void) => {
    if (!text.trim()) { after?.(); return; }
    window.speechSynthesis.cancel();
    const browserVoice = () => {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = languageRef.current.code;
      utterance.rate = 0.92;
      utterance.onend = after ?? null;
      window.speechSynthesis.speak(utterance);
    };
    void fetch(`${SPEECH_AI_URL}/speak`, {
      method: "POST", headers: { ...speechHeaders, "Content-Type": "application/json" },
      body: JSON.stringify({ text, language: languageRef.current.code }),
    }).then(async (response) => {
      if (!response.ok) throw new Error("Sarvam TTS unavailable");
      const audio = new Audio(URL.createObjectURL(await response.blob()));
      audio.onended = after ?? null;
      audio.onerror = browserVoice;
      await audio.play();
    }).catch(browserVoice);
  }, []);

  const aiReply = useCallback(async (nextStep: Step, answer: string): Promise<string | null> => {
    try {
      const response = await fetch(`${SPEECH_AI_URL}/dialogue`, {
        method: "POST", headers: { ...speechHeaders, "Content-Type": "application/json" },
        body: JSON.stringify({
          language: languageRef.current.code, step: nextStep, issue: issueRef.current,
          location: placeRef.current, injury: injuryRef.current === "" ? null : injuryRef.current === "yes",
          citizen_text: answer,
        }),
      });
      if (!response.ok) return null;
      const data = (await response.json()) as { reply: string; confidence: number };
      return data.confidence >= 0.68 && data.reply.trim() ? data.reply : null;
    } catch { return null; }
  }, []);

  const submitComplaint = useCallback(async () => {
    if (submittedRef.current) return;
    submittedRef.current = true;
    stopRecording.current?.();
    locationRequest.current++;
    setLocationStatus((status) => status === "loading" ? "idle" : status);
    setPhase("submitting");
    const transcript = `Issue: ${issueRef.current}. Location: ${placeRef.current}. Injury reported: ${injuryRef.current}.`;
    try {
      const response = await fetch(`${API_URL}/complaints`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": `${sessionRef.current}-final` },
        body: JSON.stringify({
          session_id: sessionRef.current,
          caller_phone: "browser-demo",
          transcript,
          category: detectCategory(issueRef.current),
          lang: languageRef.current.code,
          place_text: placeRef.current.slice(0, 2000),
          ...positionRef.current,
        }),
      });
      if (!response.ok) throw new Error(`API returned ${response.status}`);
      const result = (await response.json()) as { ticket_number: string; ticket_id: string };
      setTicketNumber(result.ticket_number);
      setTicketId(result.ticket_id);
      setPhase("done");
      const confirmation = languageRef.current.registered(result.ticket_number);
      setMessage(confirmation);
      setLines((old) => [...old, { role: "agent", text: confirmation }]);
      speak(confirmation);
    } catch (error) {
      submittedRef.current = false;
      const problem = `Could not register the complaint. ${error instanceof Error ? error.message : "Check that the Core API is running."}`;
      setPhase("error"); setMessage(problem);
      setLines((old) => [...old, { role: "agent", text: problem }]);
    }
  }, [speak]);

  const detectedLanguage = (code: string | undefined): Language | undefined => {
    if (!code) return undefined;
    const normalized = code.toLowerCase().replace("_", "-");
    return languages.find((item) => item.code.toLowerCase() === normalized)
      ?? languages.find((item) => item.code.split("-")[0].toLowerCase() === normalized.split("-")[0]);
  };

  const consumeAnswer = useCallback((answer: string) => {
    setLines((old) => [...old, { role: "citizen", text: answer }]);
    setMessage(answer);
    const currentStep = stepRef.current;
    if (currentStep === "issue") {
      issueRef.current = answer; setIssue(answer); stepRef.current = "place"; setStep("place");
      void aiReply("place", answer).then((reply) => listenRef.current(reply ?? languageRef.current.place));
    } else if (currentStep === "place") {
      placeRef.current = answer; setPlace(answer); stepRef.current = "injury"; setStep("injury");
      void aiReply("injury", answer).then((reply) => listenRef.current(reply ?? languageRef.current.injury));
    } else {
      const replacement = correctedPlace(answer, placeRef.current);
      if (replacement) {
        if (replacement !== placeRef.current) clearLocation();
        placeRef.current = replacement;
        setPlace(replacement);
        if (currentStep === "confirm") readSummary();
        else listenRef.current(languageRef.current.injury);
        return;
      }

      if (currentStep === "confirm" && confirmationAnswer(answer) === "yes") {
        void submitRef.current();
        return;
      }

      const injuryResponse = currentStep === "injury"
        ? injuryQuestionAnswer(answer)
        : confirmationAnswer(answer) ? null : injuryAnswer(answer);
      if (injuryResponse) {
        injuryRef.current = injuryResponse;
        setInjury(injuryResponse);
        readSummary();
      } else if (currentStep === "injury") {
        listenRef.current(languageRef.current.injury);
      } else {
        setPhase("review");
      }
    }
  }, [aiReply, clearLocation, readSummary]);

  const listen = useCallback((prompt: string) => {
    setPhase("listening"); setMessage(prompt); setLines((old) => [...old, { role: "agent", text: prompt }]);
    const currentStep = stepRef.current;
    const startRecording = async () => {
      let stream: MediaStream | undefined;
      let context: AudioContext | undefined;
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        if (submittedRef.current) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }
        const microphone = stream;
        activeStream.current = microphone;
        const recorderInstance = new MediaRecorder(microphone);
        recorder.current = recorderInstance;
        const chunks: BlobPart[] = [];
        recorderInstance.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
        const timing = createTurnRecorderTiming(currentStep === "issue" || currentStep === "place");
        let endReason: ReturnType<typeof timing.observe> = null;
        context = new AudioContext();
        const audioContext = context;
        const analyser = audioContext.createAnalyser();
        analyser.fftSize = 1024;
        audioContext.createMediaStreamSource(microphone).connect(analyser);
        const samples = new Uint8Array(analyser.fftSize);
        let timer = 0;
        let startedAt = 0;
        const watchSilence = () => {
          if (recorderInstance.state !== "recording") return;
          analyser.getByteTimeDomainData(samples);
          let power = 0;
          for (const value of samples) { const centered = (value - 128) / 128; power += centered * centered; }
          const rms = Math.sqrt(power / samples.length);
          endReason = timing.observe(performance.now() - startedAt, rms);
          if (endReason) { recorderInstance.stop(); return; }
          timer = window.setTimeout(watchSilence, 120);
        };
        recorderInstance.onstop = async () => {
          window.clearTimeout(timer);
          microphone.getTracks().forEach((track) => track.stop());
          if (recorder.current !== recorderInstance) {
            await audioContext.close();
            return;
          }
          recorder.current = null;
          activeStream.current = null;
          stopRecording.current = null;
          setRecording(false);
          await audioContext.close();
          if (submittedRef.current) return;
          if (endReason === "time-limit") {
            setPhase("error");
            setMessage("The recording reached its limit while you were speaking. Tap Continue and try again with a shorter answer.");
            return;
          }
          const blob = new Blob(chunks, { type: recorderInstance.mimeType || "audio/webm" });
          if (endReason === "no-speech" || !blob.size) { setPhase("error"); setMessage("I didn’t hear speech. Tap Continue and try again, speaking closer to the microphone."); return; }
          setPhase("transcribing"); setMessage("I heard you. Transcribing your answer…");
          try {
            const form = new FormData();
            form.append("audio", blob, "answer.webm");
            if (currentStep === "place") form.append("context", "bengaluru_location");
            form.append("language", autoDetectRef.current && currentStep === "issue" ? "unknown" : languageRef.current.code);
            const response = await fetch(`${SPEECH_AI_URL}/transcribe`, {
              method: "POST", headers: speechHeaders, body: form,
            });
            if (!response.ok) throw new Error(`Speech service returned ${response.status}`);
            const data = (await response.json()) as { text: string; language?: string };
            if (submittedRef.current) return;
            if (!data.text.trim()) throw new Error("No words were recognized");
            if (autoDetectRef.current && stepRef.current === "issue") {
              const match = detectedLanguage(data.language);
              autoDetectRef.current = false;
              setAutoDetectLanguage(false);
              if (match) {
                languageRef.current = match;
                setLanguage(match);
                setMessage(`Detected ${match.label}. I’ll continue in ${match.label}.`);
              } else {
                setMessage(`Could not identify the language; continuing in ${languageRef.current.label}.`);
              }
            }
            consumeAnswer(data.text.trim());
          } catch (error) {
            setPhase("error");
            setMessage(`Could not transcribe audio: ${error instanceof Error ? error.message : "speech service unavailable"}. Check the speech service and try again.`);
          }
        };
        recorderInstance.start(250);
        startedAt = performance.now();
        stopRecording.current = () => { if (recorderInstance.state !== "inactive") recorderInstance.stop(); };
        setRecording(true);
        watchSilence();
      } catch (error) {
        stream?.getTracks().forEach((track) => track.stop());
        if (context) void context.close().catch(() => undefined);
        activeStream.current = null;
        setRecording(false);
        setPhase("error");
        setMessage(`Microphone unavailable: ${error instanceof Error ? error.message : "allow microphone access and retry"}`);
      }
    };
    if (!prompt.trim()) void startRecording();
    else speak(prompt, () => { void startRecording(); });
  }, [consumeAnswer, speak]);

  listenRef.current = listen;
  submitRef.current = submitComplaint;

  const begin = () => {
    submittedRef.current = false;
    clearLocation();
    issueRef.current = ""; placeRef.current = ""; injuryRef.current = "";
    setIssue(""); setPlace(""); setInjury(""); setLines([]); setTicketNumber("");
    sessionRef.current = `web_${crypto.randomUUID()}`;
    stepRef.current = "issue"; setStep("issue");
    if (autoDetectRef.current) listen("");
    else listen(languageRef.current.hello);
  };

  const reset = () => {
    clearLocation();
    stopRecording.current?.(); activeStream.current?.getTracks().forEach((track) => track.stop());
    window.speechSynthesis.cancel();
    setRecording(false);
    autoDetectRef.current = true;
    setAutoDetectLanguage(true);
    languageRef.current = languages[0];
    setLanguage(languages[0]);
    setIssue(""); setPlace(""); setInjury(""); setLines([]); setTicketNumber(""); setPhase("idle"); setStep("issue");
    setMessage("Start a voice report to talk with the agent.");
  };

  const continueAfterError = () => {
    if (autoDetectRef.current && stepRef.current === "issue") { listen(""); return; }
    if (step === "confirm") { readSummary(); return; }
    listen(step === "issue" ? languageRef.current.hello : step === "place" ? languageRef.current.place : languageRef.current.injury);
  };

  return (
    <main className="mx-auto flex min-h-screen max-w-3xl flex-col px-5 py-8 sm:px-8">
      <Link href="/" className="mb-8 text-sm text-teal-800 hover:underline">← Officer dashboard</Link>
      <header className="mb-8">
        <p className="mb-2 text-sm font-semibold uppercase tracking-[0.2em] text-teal-700">Awaaz Setu · Citizen voice agent</p>
        <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">Let’s report this together.</h1>
        <p className="mt-3 max-w-xl text-slate-600">The agent will ask what happened, where it happened, whether anyone was hurt, then read the complaint back before filing.</p>
      </header>

      <section className="rounded-3xl border border-slate-200 bg-white p-5 shadow-sm sm:p-8">
      <label htmlFor="language" className="mb-2 block text-sm font-medium">Conversation language</label>
        <select id="language" value={autoDetectLanguage ? "auto" : language.code} disabled={phase === "listening" || phase === "transcribing" || phase === "submitting"}
          onChange={(event) => {
            if (event.target.value === "auto") { autoDetectRef.current = true; setAutoDetectLanguage(true); return; }
            const selected = languages.find((item) => item.code === event.target.value) ?? languages[0];
            languageRef.current = selected; setLanguage(selected); autoDetectRef.current = false; setAutoDetectLanguage(false);
          }}
          className="mb-6 w-full rounded-xl border border-slate-300 bg-white px-4 py-3">
          <option value="auto">Detect automatically from your first response</option>
          {languages.map((item) => <option key={item.code} value={item.code}>{item.label}</option>)}
        </select>

        <div className="mb-5 max-h-[360px] min-h-40 space-y-3 overflow-y-auto rounded-2xl bg-slate-50 p-4" aria-live="polite">
          {lines.length === 0 && <p className="pt-10 text-center text-sm text-slate-500">Your conversation will appear here.</p>}
          {lines.map((line, index) => <div key={`${index}-${line.role}`} className={`flex ${line.role === "citizen" ? "justify-end" : "justify-start"}`}>
            <div className={`max-w-[88%] rounded-2xl px-4 py-3 ${line.role === "citizen" ? "bg-teal-800 text-white" : "bg-white text-slate-900 shadow-sm"}`}>
              <p className="mb-1 text-[10px] font-bold uppercase tracking-wide opacity-70">{line.role === "citizen" ? "You" : "Awaaz Setu"}</p>
              <p>{line.text}</p>
            </div>
          </div>)}
        </div>

        {phase === "listening" && <div className="mb-4 flex items-center gap-3 rounded-xl bg-amber-50 p-3 text-amber-950"><span className="h-3 w-3 animate-pulse rounded-full bg-amber-500" />{recording ? "Listening. Speak naturally, or tap Finish answer when you’re done." : "Getting ready to listen…"}</div>}
        {phase === "transcribing" && <div className="mb-4 flex items-center gap-3 rounded-xl bg-sky-50 p-3 text-sky-950"><span className="h-3 w-3 animate-pulse rounded-full bg-sky-500" />Transcribing your answer…</div>}
        {phase === "idle" && <button onClick={begin} className="rounded-xl bg-teal-800 px-5 py-3 font-semibold text-white hover:bg-teal-900">Start conversation</button>}
        {phase === "error" && <div className="flex flex-wrap gap-3"><p className="basis-full text-sm text-rose-700">{message}</p><button onClick={continueAfterError} className="rounded-xl bg-teal-800 px-5 py-3 font-semibold text-white">Continue conversation</button></div>}
        {phase === "review" && (
          <div className="space-y-3 rounded-xl border border-slate-200 p-4 text-sm">
            <p>Correct the complaint details, then review them before registering.</p>
            <label className="block">Issue
              <input value={issue} onChange={(event) => {
                issueRef.current = event.target.value;
                setIssue(event.target.value);
              }} className="mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2" />
            </label>
            <label className="block">Anyone injured?
              <select value={injury} onChange={(event) => {
                injuryRef.current = event.target.value;
                setInjury(event.target.value);
              }} className="mt-1 block rounded-lg border border-slate-300 px-3 py-2">
                <option value="yes">Yes</option>
                <option value="no">No</option>
              </select>
            </label>
            <button type="button" onClick={readSummary} disabled={!issue.trim() || !place.trim()}
              className="rounded-lg bg-teal-800 px-3 py-2 font-medium text-white disabled:opacity-50">
              Read corrected complaint
            </button>
          </div>
        )}
        {step === "confirm" && phase === "listening" && <button onClick={() => void submitComplaint()} className="ml-3 rounded-xl bg-teal-800 px-5 py-3 font-semibold text-white">Confirm and register</button>}
        {phase === "submitting" && <button disabled className="rounded-xl bg-slate-300 px-5 py-3 font-semibold">Registering complaint…</button>}
        {phase === "done" && <div className="flex flex-wrap items-center gap-3"><p className="rounded-xl bg-emerald-50 p-4 font-semibold text-emerald-900">Ticket {ticketNumber} registered.</p><button onClick={() => speak(languageRef.current.readback(issueRef.current, placeRef.current, injuryRef.current, ticketNumber))} className="rounded-xl border border-teal-800 px-5 py-3 font-semibold text-teal-900">Repeat complaint aloud</button><button onClick={reset} className="rounded-xl border border-slate-300 px-5 py-3 font-semibold">Start another report</button></div>}
        {phase === "listening" && recording && <button onClick={() => stopRecording.current?.()} className="ml-3 rounded-xl border border-slate-300 px-5 py-3 font-semibold">Finish answer</button>}
        {phase === "done" && ticketId && (
          <ComplaintLocation key={ticketId} apiUrl={API_URL} ticketId={ticketId} />
        )}

        {phase !== "idle" && <div className="mt-6 border-t border-slate-200 pt-4 text-sm text-slate-600">
          <p className="font-semibold text-slate-800">Complaint details captured</p>
          <p className="mt-1">Issue: {issue || "waiting for your answer"} · Location: {place || "not asked yet"} · Injury: {injury || "not asked yet"}</p>
          <p className="mt-2">Conversation step: {step}</p>
        </div>}
        {phase !== "idle" && phase !== "submitting" && phase !== "done" && (
          <div className="mt-4 border-t border-slate-200 pt-4 text-sm">
            {(step === "injury" || phase === "review") && (
              <label className="mb-4 block">
                <span className="font-medium text-slate-800">Check or correct the reported place</span>
                <input
                  value={place}
                  maxLength={2000}
                  onChange={(event) => {
                    placeRef.current = event.target.value;
                    setPlace(event.target.value);
                  }}
                  className="mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </label>
            )}
            <p className="mb-2 text-slate-600">If you’re at the issue, you can attach your device location.</p>
            {locationStatus === "attached" || locationStatus === "loading" ? (
              <button type="button" onClick={clearLocation} className="font-medium text-teal-800 underline">
                {locationStatus === "attached" ? "Remove attached location" : "Cancel location lookup"}
              </button>
            ) : (
              <button type="button" onClick={attachLocation} className="font-medium text-teal-800 underline">
                Use my current location
              </button>
            )}
            {locationStatus !== "attached" && locationStatus !== "loading" && (
              <button type="button" onClick={() => setShowPicker((open) => !open)}
                aria-expanded={showPicker} className="ml-4 font-medium text-teal-800 underline">
                {showPicker ? "Close location map" : "Choose a location on the map"}
              </button>
            )}
            {showPicker && locationStatus !== "attached" && locationStatus !== "loading" && (
              <div className="mt-3">
                <p className="mb-2 text-slate-600">Click the issue location, or focus the map and press Enter to select its center.</p>
                <TicketMap tickets={[]} compact onPick={choosePin} selectedPoint={selectedPin} />
                <button type="button" disabled={!selectedPin} onClick={() => {
                  if (!selectedPin) return;
                  positionRef.current = { ...selectedPin, location_source: "map_pin" };
                  setLocationStatus("attached");
                  setShowPicker(false);
                }} className="mt-2 rounded-lg border border-slate-300 px-3 py-2 font-medium disabled:opacity-50">
                  Attach selected pin
                </button>
              </div>
            )}
            <p role="status" className="mt-2 text-slate-600">
              {locationStatus === "attached" && (positionRef.current?.location_source === "map_pin" ? "Map pin attached." : "Device location attached.")}
              {locationStatus === "loading" && "Finding your location. You can submit without it."}
              {locationStatus === "unavailable" && "Location unavailable. You can still file with the spoken place."}
            </p>
          </div>
        )}
      </section>
      <p className="mt-5 text-xs leading-relaxed text-slate-500">Speech is recorded in short turns and transcribed by Saaras when configured, with local faster-whisper as the no-key fallback. Browser speech is used only as a fallback for agent playback. The ticket is created only after confirmation.</p>
    </main>
  );
}
