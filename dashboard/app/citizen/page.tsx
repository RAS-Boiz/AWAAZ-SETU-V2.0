"use client";

import Link from "next/link";
import { useCallback, useRef, useState } from "react";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const languages = [
  { code: "hi-IN", label: "हिन्दी", hello: "नमस्ते। अपनी समस्या बताइए।", place: "यह समस्या कहाँ है? कृपया जगह या नज़दीकी पहचान बताइए।", injury: "क्या इस समस्या से किसी को चोट लगी है? हाँ या नहीं बताइए।", confirm: "मैं आपकी शिकायत दोहरा रहा हूँ। क्या यह सही है? हाँ या नहीं बोलिए।", correction: "ठीक है, कृपया समस्या फिर से बताइए।" },
  { code: "en-IN", label: "English", hello: "Hello. Please describe the civic problem.", place: "Where is this problem? Tell me the area or a nearby landmark.", injury: "Has anyone been injured because of this problem? Please say yes or no.", confirm: "Here is your complaint. Is this correct? Please say yes or no.", correction: "Okay. Please describe the problem again." },
  { code: "ta-IN", label: "தமிழ்", hello: "வணக்கம். உங்கள் பிரச்சனையைச் சொல்லுங்கள்.", place: "இந்த பிரச்சனை எங்கே உள்ளது? அருகிலுள்ள இடத்தைச் சொல்லுங்கள்.", injury: "இந்த பிரச்சனையால் யாருக்காவது காயம் ஏற்பட்டதா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.", confirm: "உங்கள் புகாரை மீண்டும் சொல்கிறேன். இது சரியா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.", correction: "சரி. பிரச்சனையை மீண்டும் சொல்லுங்கள்." },
  { code: "bn-IN", label: "বাংলা", hello: "নমস্কার। আপনার সমস্যাটি বলুন।", place: "সমস্যাটি কোথায়? কাছের কোনো পরিচিত জায়গার নাম বলুন।", injury: "এই সমস্যায় কেউ কি আহত হয়েছেন? হ্যাঁ বা না বলুন।", confirm: "আপনার অভিযোগটি আবার বলছি। এটি কি ঠিক? হ্যাঁ বা না বলুন।", correction: "ঠিক আছে। সমস্যাটি আবার বলুন।" },
  { code: "mr-IN", label: "मराठी", hello: "नमस्कार. तुमची समस्या सांगा.", place: "ही समस्या कुठे आहे? जवळची ओळखीची जागा सांगा.", injury: "या समस्येमुळे कोणाला दुखापत झाली आहे का? हो किंवा नाही सांगा.", confirm: "तुमची तक्रार पुन्हा सांगतो. हे बरोबर आहे का? हो किंवा नाही सांगा.", correction: "ठीक आहे. समस्या पुन्हा सांगा." },
];
type Language = (typeof languages)[number];
type Category = "pothole" | "water" | "garbage" | "streetlight" | "drain" | "other";
type Phase = "idle" | "listening" | "submitting" | "done" | "error";
type Step = "issue" | "place" | "injury" | "confirm";
type SpeechResult = { isFinal: boolean; 0: { transcript: string } };
type SpeechEvent = { resultIndex: number; results: ArrayLike<SpeechResult> };
type Recognition = {
  lang: string; continuous: boolean; interimResults: boolean;
  onresult: ((event: SpeechEvent) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null; start(): void; stop(): void;
};
type RecognitionConstructor = new () => Recognition;
type ChatLine = { role: "agent" | "citizen"; text: string };

function recognitionConstructor(): RecognitionConstructor | undefined {
  const w = window as Window & { SpeechRecognition?: RecognitionConstructor; webkitSpeechRecognition?: RecognitionConstructor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition;
}

function detectCategory(text: string): Category {
  const value = text.toLocaleLowerCase();
  const rules: [Category, string[]][] = [
    ["pothole", ["pothole", "road", "गड्ढा", "सड़क", "குழி", "சாலை", "রাস্তা", "গর্ত"]],
    ["water", ["water", "tap", "पानी", "नल", "தண்ணீர்", "குடிநீர்", "পানি", "জল"]],
    ["garbage", ["garbage", "trash", "कचरा", "குப்பை", "আবর্জনা", "ময়লা"]],
    ["streetlight", ["streetlight", "street light", "light", "बत्ती", "விளக்கு", "বাতি"]],
    ["drain", ["drain", "sewage", "नाली", "கழிவுநீர்", "নর্দমা"]],
  ];
  return rules.find(([, words]) => words.some((word) => value.includes(word)))?.[0] ?? "other";
}

function isYes(text: string): boolean { return /\b(yes|yeah|haan|han|हाँ|हां|हो|ஆமாம்|ஆம்|হ্যাঁ|होय)\b/i.test(text); }
function isNo(text: string): boolean { return /\b(no|nahin|nahi|नहीं|नही|இல்லை|இல்ல|না|नाही)\b/i.test(text); }

export default function CitizenCall() {
  const [language, setLanguage] = useState<Language>(languages[0]);
  const [phase, setPhase] = useState<Phase>("idle");
  const [step, setStep] = useState<Step>("issue");
  const [issue, setIssue] = useState("");
  const [place, setPlace] = useState("");
  const [injury, setInjury] = useState("");
  const [lines, setLines] = useState<ChatLine[]>([]);
  const [message, setMessage] = useState("Start a voice report to talk with the agent.");
  const [ticketNumber, setTicketNumber] = useState("");
  const recognition = useRef<Recognition | null>(null);
  const stepRef = useRef<Step>("issue");
  const issueRef = useRef("");
  const placeRef = useRef("");
  const injuryRef = useRef("");
  const sessionRef = useRef("");

  const speak = useCallback((text: string, after?: () => void) => {
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = language.code;
    utterance.rate = 0.92;
    utterance.onend = after ?? null;
    window.speechSynthesis.speak(utterance);
  }, [language]);

  const submitComplaint = useCallback(async () => {
    setPhase("submitting");
    const transcript = `Issue: ${issueRef.current}. Location: ${placeRef.current}. Injury reported: ${injuryRef.current}.`;
    try {
      const response = await fetch(`${API_URL}/complaints`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": `${sessionRef.current}-final` },
        body: JSON.stringify({ session_id: sessionRef.current, caller_phone: "browser-demo", transcript, category: detectCategory(issueRef.current), lang: language.code }),
      });
      if (!response.ok) throw new Error(`API returned ${response.status}`);
      const result = (await response.json()) as { ticket_number: string };
      setTicketNumber(result.ticket_number);
      setPhase("done");
      const confirmation = `Your complaint is registered as ${result.ticket_number}.`;
      setMessage(confirmation);
      setLines((old) => [...old, { role: "agent", text: confirmation }]);
      speak(confirmation);
    } catch (error) {
      const problem = `Could not register the complaint. ${error instanceof Error ? error.message : "Check that the Core API is running."}`;
      setPhase("error"); setMessage(problem);
      setLines((old) => [...old, { role: "agent", text: problem }]);
    }
  }, [language, speak]);

  const listen = useCallback((prompt: string) => {
    const Constructor = recognitionConstructor();
    if (!Constructor) {
      const problem = "Live speech recognition is unavailable. Use Chrome or Edge and allow microphone access.";
      setPhase("error"); setMessage(problem); setLines((old) => [...old, { role: "agent", text: problem }]);
      return;
    }
    setPhase("listening"); setMessage(prompt); setLines((old) => [...old, { role: "agent", text: prompt }]);
    const startRecognition = () => {
      const instance = new Constructor();
      recognition.current = instance;
      instance.lang = language.code; instance.continuous = false; instance.interimResults = true;
      let captured = false;
      instance.onresult = (event) => {
        let answer = "";
        for (let i = event.resultIndex; i < event.results.length; i += 1) if (event.results[i].isFinal) answer += `${event.results[i][0].transcript} `;
        answer = answer.trim();
        if (!answer) return;
        captured = true;
        setLines((old) => [...old, { role: "citizen", text: answer }]);
        setMessage(answer);
        const currentStep = stepRef.current;
        if (currentStep === "issue") {
          issueRef.current = answer; setIssue(answer); stepRef.current = "place"; setStep("place");
          window.setTimeout(() => listenRef.current(language.place), 250);
        } else if (currentStep === "place") {
          placeRef.current = answer; setPlace(answer); stepRef.current = "injury"; setStep("injury");
          window.setTimeout(() => listenRef.current(language.injury), 250);
        } else if (currentStep === "injury") {
          injuryRef.current = isYes(answer) ? "yes" : isNo(answer) ? "no" : answer;
          setInjury(injuryRef.current); stepRef.current = "confirm"; setStep("confirm");
          const summary = `I understood: ${issueRef.current}. Location: ${placeRef.current}. Injury reported: ${injuryRef.current}. Is this correct?`;
          window.setTimeout(() => listenRef.current(`${summary} ${language.confirm}`), 250);
        } else if (currentStep === "confirm") {
          if (isYes(answer)) void submitRef.current();
          else if (isNo(answer)) {
            issueRef.current = ""; placeRef.current = ""; injuryRef.current = "";
            setIssue(""); setPlace(""); setInjury(""); stepRef.current = "issue"; setStep("issue");
            window.setTimeout(() => listenRef.current(language.correction), 250);
          } else {
            window.setTimeout(() => listenRef.current(language.confirm), 250);
          }
        }
      };
      instance.onerror = (event) => {
        if (event.error === "no-speech") {
          setMessage("I didn’t hear anything. Tap Continue and try speaking again."); setPhase("error");
        } else {
          setMessage(`Microphone problem: ${event.error}. Check browser permission and retry.`); setPhase("error");
        }
      };
      instance.onend = () => { if (!captured && stepRef.current !== "issue") setPhase((current) => current === "listening" ? "error" : current); };
      try { instance.start(); } catch { setPhase("error"); setMessage("Microphone is busy. Try again in a moment."); }
    };
    speak(prompt, startRecognition);
  }, [language, speak]);

  const listenRef = useRef(listen);
  listenRef.current = listen;
  const submitRef = useRef(submitComplaint);
  submitRef.current = submitComplaint;

  const begin = () => {
    issueRef.current = ""; placeRef.current = ""; injuryRef.current = "";
    setIssue(""); setPlace(""); setInjury(""); setLines([]); setTicketNumber("");
    sessionRef.current = `web_${crypto.randomUUID()}`;
    stepRef.current = "issue"; setStep("issue");
    listen(language.hello);
  };

  const reset = () => {
    recognition.current?.stop(); window.speechSynthesis.cancel();
    setIssue(""); setPlace(""); setInjury(""); setLines([]); setTicketNumber(""); setPhase("idle"); setStep("issue");
    setMessage("Start a voice report to talk with the agent.");
  };

  const continueAfterError = () => listen(step === "issue" ? language.hello : step === "place" ? language.place : step === "injury" ? language.injury : language.confirm);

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
        <select id="language" value={language.code} disabled={phase === "listening" || phase === "submitting"}
          onChange={(event) => setLanguage(languages.find((item) => item.code === event.target.value) ?? languages[0])}
          className="mb-6 w-full rounded-xl border border-slate-300 bg-white px-4 py-3">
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

        {phase === "listening" && <div className="mb-4 flex items-center gap-3 rounded-xl bg-amber-50 p-3 text-amber-950"><span className="h-3 w-3 animate-pulse rounded-full bg-amber-500" />Listening for your answer…</div>}
        {phase === "idle" && <button onClick={begin} className="rounded-xl bg-teal-800 px-5 py-3 font-semibold text-white hover:bg-teal-900">Start conversation</button>}
        {phase === "error" && <div className="flex flex-wrap gap-3"><p className="basis-full text-sm text-rose-700">{message}</p><button onClick={continueAfterError} className="rounded-xl bg-teal-800 px-5 py-3 font-semibold text-white">Continue conversation</button></div>}
        {step === "confirm" && phase === "listening" && <button onClick={() => void submitComplaint()} className="ml-3 rounded-xl bg-teal-800 px-5 py-3 font-semibold text-white">Confirm and register</button>}
        {phase === "submitting" && <button disabled className="rounded-xl bg-slate-300 px-5 py-3 font-semibold">Registering complaint…</button>}
        {phase === "done" && <div className="flex flex-wrap items-center gap-3"><p className="rounded-xl bg-emerald-50 p-4 font-semibold text-emerald-900">Ticket {ticketNumber} registered.</p><button onClick={reset} className="rounded-xl border border-slate-300 px-5 py-3 font-semibold">Start another report</button></div>}
        {phase !== "idle" && phase !== "done" && phase !== "submitting" && <button onClick={() => recognition.current?.stop()} className="ml-3 rounded-xl border border-slate-300 px-5 py-3 font-semibold">Stop</button>}

        {phase !== "idle" && <div className="mt-6 border-t border-slate-200 pt-4 text-sm text-slate-600">
          <p className="font-semibold text-slate-800">Complaint details captured</p>
          <p className="mt-1">Issue: {issue || "waiting for your answer"} · Location: {place || "not asked yet"} · Injury: {injury || "not asked yet"}</p>
          <p className="mt-2">Conversation step: {step}</p>
        </div>}
      </section>
      <p className="mt-5 text-xs leading-relaxed text-slate-500">Demo uses browser speech recognition and speech playback; Chrome/Edge and microphone permission are recommended. The issue category is inferred with simple keyword rules. The ticket is created only after confirmation.</p>
    </main>
  );
}
