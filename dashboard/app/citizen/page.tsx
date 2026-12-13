"use client";

import ComplaintLocation from "./complaint-location";
import dynamic from "next/dynamic";
import { categoryColors, categoryLabels } from "../categories";
import { useCallback, useEffect, useRef, useState } from "react";
import { createTurnRecorderTiming } from "./recording";
import { HELPLINE, HELPLINE_TEL } from "../helpline";

const TicketMap = dynamic(() => import("../ticket-map"), { ssr: false });

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const SPEECH_AI_URL = process.env.NEXT_PUBLIC_SPEECH_AI_URL ?? "http://localhost:8200";
const speechHeaders: Record<string, string> = SPEECH_AI_URL === "/api/shared-speech"
  ? { "X-Awaaz-Shared-Speech": "1" }
  : {};
const languages = [
  { code: "hi-IN", verify: "आपकी शिकायत तैयार है। दर्ज करने के लिए नीचे अपना मोबाइल नंबर डालें। हम आपको एक सत्यापन कोड भेजेंगे।", label: "हिन्दी", hello: "नमस्ते। अपनी समस्या बताइए।", place: "यह समस्या कहाँ है? कृपया जगह या नज़दीकी पहचान बताइए।", injury: "क्या इस समस्या से किसी को चोट लगी है? हाँ या नहीं बताइए।", confirm: "मैं आपकी शिकायत दोहरा रहा हूँ। क्या यह सही है? हाँ या नहीं बोलिए।", correction: "ठीक है, कृपया समस्या फिर से बताइए।", registered: (id: string) => `आपकी शिकायत दर्ज हो गई है। टिकट नंबर ${id}।`, readback: (issue: string, place: string, injury: string, id: string) => `आपकी शिकायत: ${issue}। जगह: ${place}। चोट की जानकारी: ${injury === "yes" ? "हाँ" : injury === "no" ? "नहीं" : injury}। टिकट नंबर ${id}।` },
  { code: "en-IN", verify: "Your complaint is ready. To file it, enter your mobile number below. We will send you a verification code.", label: "English", hello: "Hello. Please describe the civic problem.", place: "Where is this problem? Tell me the area or a nearby landmark.", injury: "Has anyone been injured because of this problem? Please say yes or no.", confirm: "Here is your complaint. Is this correct? Please say yes or no.", correction: "Okay. Please describe the problem again.", registered: (id: string) => `Your complaint is registered. Ticket number ${id}.`, readback: (issue: string, place: string, injury: string, id: string) => `Your complaint is ${issue}. Location: ${place}. Injury reported: ${injury}. Ticket number ${id}.` },
  { code: "te-IN", verify: "మీ ఫిర్యాదు సిద్ధంగా ఉంది. దాన్ని నమోదు చేయడానికి కింద మీ మొబైల్ నంబర్ ఇవ్వండి. మేము మీకు ధృవీకరణ కోడ్ పంపుతాము.", label: "తెలుగు", hello: "నమస్కారం. మీ సమస్యను చెప్పండి.", place: "ఈ సమస్య ఎక్కడ ఉంది? దగ్గరలోని గుర్తింపు ఉన్న ప్రదేశం చెప్పండి.", injury: "ఈ సమస్య వల్ల ఎవరికైనా గాయమైందా? అవును లేదా కాదు అని చెప్పండి.", confirm: "మీ ఫిర్యాదును మళ్లీ చెబుతున్నాను. ఇది సరైనదేనా? అవును లేదా కాదు అని చెప్పండి.", correction: "సరే. సమస్యను మళ్లీ చెప్పండి.", registered: (id: string) => `మీ ఫిర్యాదు నమోదు చేయబడింది. టికెట్ నంబర్ ${id}.`, readback: (issue: string, place: string, injury: string, id: string) => `మీ ఫిర్యాదు: ${issue}. స్థలం: ${place}. గాయం గురించి: ${injury === "yes" ? "అవును" : injury === "no" ? "కాదు" : injury}. టికెట్ నంబర్ ${id}.` },
  { code: "ta-IN", verify: "உங்கள் புகார் தயாராக உள்ளது. அதைப் பதிவு செய்ய, கீழே உங்கள் கைபேசி எண்ணை உள்ளிடுங்கள். உங்களுக்கு ஒரு சரிபார்ப்புக் குறியீட்டை அனுப்புவோம்.", label: "தமிழ்", hello: "வணக்கம். உங்கள் பிரச்சனையைச் சொல்லுங்கள்.", place: "இந்த பிரச்சனை எங்கே உள்ளது? அருகிலுள்ள இடத்தைச் சொல்லுங்கள்.", injury: "இந்த பிரச்சனையால் யாருக்காவது காயம் ஏற்பட்டதா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.", confirm: "உங்கள் புகாரை மீண்டும் சொல்கிறேன். இது சரியா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.", correction: "சரி. பிரச்சனையை மீண்டும் சொல்லுங்கள்.", registered: (id: string) => `உங்கள் புகார் பதிவு செய்யப்பட்டது. டிக்கெட் எண் ${id}.`, readback: (issue: string, place: string, injury: string, id: string) => `உங்கள் புகார்: ${issue}. இடம்: ${place}. காயம் குறித்த தகவல்: ${injury === "yes" ? "ஆம்" : injury === "no" ? "இல்லை" : injury}. டிக்கெட் எண் ${id}.` },
  { code: "bn-IN", verify: "আপনার অভিযোগ তৈরি। এটি নথিভুক্ত করতে নিচে আপনার মোবাইল নম্বর লিখুন। আমরা আপনাকে একটি যাচাইকরণ কোড পাঠাব।", label: "বাংলা", hello: "নমস্কার। আপনার সমস্যাটি বলুন।", place: "সমস্যাটি কোথায়? কাছের কোনো পরিচিত জায়গার নাম বলুন।", injury: "এই সমস্যায় কেউ কি আহত হয়েছেন? হ্যাঁ বা না বলুন।", confirm: "আপনার অভিযোগটি আবার বলছি। এটি কি ঠিক? হ্যাঁ বা না বলুন।", correction: "ঠিক আছে। সমস্যাটি আবার বলুন।", registered: (id: string) => `আপনার অভিযোগ নথিভুক্ত হয়েছে। টিকিট নম্বর ${id}।`, readback: (issue: string, place: string, injury: string, id: string) => `আপনার অভিযোগ: ${issue}। স্থান: ${place}। আঘাতের তথ্য: ${injury === "yes" ? "হ্যাঁ" : injury === "no" ? "না" : injury}। টিকিট নম্বর ${id}।` },
  { code: "mr-IN", verify: "तुमची तक्रार तयार आहे. ती नोंदवण्यासाठी खाली तुमचा मोबाईल नंबर टाका. आम्ही तुम्हाला पडताळणी कोड पाठवू.", label: "मराठी", hello: "नमस्कार. तुमची समस्या सांगा.", place: "ही समस्या कुठे आहे? जवळची ओळखीची जागा सांगा.", injury: "या समस्येमुळे कोणाला दुखापत झाली आहे का? हो किंवा नाही सांगा.", confirm: "तुमची तक्रार पुन्हा सांगतो. हे बरोबर आहे का? हो किंवा नाही सांगा.", correction: "ठीक आहे. समस्या पुन्हा सांगा.", registered: (id: string) => `तुमची तक्रार नोंदवली आहे. तिकीट क्रमांक ${id}.`, readback: (issue: string, place: string, injury: string, id: string) => `तुमची तक्रार: ${issue}. ठिकाण: ${place}. दुखापतीची माहिती: ${injury === "yes" ? "हो" : injury === "no" ? "नाही" : injury}. तिकीट क्रमांक ${id}.` },
  { code: "kn-IN", verify: "ನಿಮ್ಮ ದೂರು ಸಿದ್ಧವಾಗಿದೆ. ಅದನ್ನು ದಾಖಲಿಸಲು ಕೆಳಗೆ ನಿಮ್ಮ ಮೊಬೈಲ್ ಸಂಖ್ಯೆಯನ್ನು ನಮೂದಿಸಿ. ನಾವು ನಿಮಗೆ ಪರಿಶೀಲನಾ ಕೋಡ್ ಕಳುಹಿಸುತ್ತೇವೆ.", label: "ಕನ್ನಡ", hello: "ನಮಸ್ಕಾರ. ನಿಮ್ಮ ಸಮಸ್ಯೆಯನ್ನು ವಿವರಿಸಿ.", place: "ಈ ಸಮಸ್ಯೆ ಎಲ್ಲಿದೆ? ಹತ್ತಿರದ ಗುರುತಿನ ಸ್ಥಳವನ್ನು ತಿಳಿಸಿ.", injury: "ಈ ಸಮಸ್ಯೆಯಿಂದ ಯಾರಿಗಾದರೂ ಗಾಯವಾಗಿದೆಯೇ? ಹೌದು ಅಥವಾ ಇಲ್ಲ ಎಂದು ಹೇಳಿ.", confirm: "ನಿಮ್ಮ ದೂರನ್ನು ಮತ್ತೆ ಹೇಳುತ್ತಿದ್ದೇನೆ. ಇದು ಸರಿಯಾಗಿದೆಯೇ? ಹೌದು ಅಥವಾ ಇಲ್ಲ ಎಂದು ಹೇಳಿ.", correction: "ಸರಿ. ಸಮಸ್ಯೆಯನ್ನು ಮತ್ತೊಮ್ಮೆ ವಿವರಿಸಿ.", registered: (id: string) => `ನಿಮ್ಮ ದೂರು ದಾಖಲಾಗಿದೆ. ಟಿಕೆಟ್ ಸಂಖ್ಯೆ ${id}.`, readback: (issue: string, place: string, injury: string, id: string) => `ನಿಮ್ಮ ದೂರು: ${issue}. ಸ್ಥಳ: ${place}. ಗಾಯದ ಮಾಹಿತಿ: ${injury === "yes" ? "ಹೌದು" : injury === "no" ? "ಇಲ್ಲ" : injury}. ಟಿಕೆಟ್ ಸಂಖ್ಯೆ ${id}.` },
  { code: "ml-IN", verify: "നിങ്ങളുടെ പരാതി തയ്യാറാണ്. അത് രജിസ്റ്റർ ചെയ്യാൻ താഴെ നിങ്ങളുടെ മൊബൈൽ നമ്പർ നൽകുക. ഞങ്ങൾ നിങ്ങൾക്ക് ഒരു സ്ഥിരീകരണ കോഡ് അയയ്ക്കും.", label: "മലയാളം", hello: "നമസ്കാരം. നിങ്ങളുടെ പ്രശ്നം വിശദീകരിക്കൂ.", place: "ഈ പ്രശ്നം എവിടെയാണ്? അടുത്തുള്ള ഒരു അടയാളസ്ഥലം പറയൂ.", injury: "ഈ പ്രശ്നം കാരണം ആർക്കെങ്കിലും പരിക്കേറ്റോ? അതെ അല്ലെങ്കിൽ ഇല്ല എന്ന് പറയൂ.", confirm: "നിങ്ങളുടെ പരാതി വീണ്ടും പറയാം. ഇത് ശരിയാണോ? അതെ അല്ലെങ്കിൽ ഇല്ല എന്ന് പറയൂ.", correction: "ശരി. പ്രശ്നം വീണ്ടും വിശദീകരിക്കൂ.", registered: (id: string) => `നിങ്ങളുടെ പരാതി രജിസ്റ്റർ ചെയ്തു. ടിക്കറ്റ് നമ്പർ ${id}.`, readback: (issue: string, place: string, injury: string, id: string) => `നിങ്ങളുടെ പരാതി: ${issue}. സ്ഥലം: ${place}. പരിക്കിന്റെ വിവരം: ${injury === "yes" ? "അതെ" : injury === "no" ? "ഇല്ല" : injury}. ടിക്കറ്റ് നമ്പർ ${id}.` },
];
type Language = (typeof languages)[number];
type Category = "pothole" | "water" | "garbage" | "streetlight" | "drain" | "other";
type Phase = "idle" | "listening" | "transcribing" | "verifying" | "submitting" | "done" | "error";
type CitizenAuth = { token: string; phone: string; expiresAt: number };
type Step = "issue" | "place" | "injury" | "confirm";
type ChatLine = { role: "agent" | "citizen"; text: string };

function detectCategory(text: string): Category {
  const value = text.toLocaleLowerCase();
  const rules: [Category, string[]][] = [
    ["pothole", ["pothole", "road", "गड्ढा", "सड़क", "குழி", "சாலை", "রাস্তা", "গর্ত", "గుంత", "రోడ్డు", "ಗುಂಡಿ", "ರಸ್ತೆ", "കുഴി", "റോഡ്"]],
    ["water", ["water", "tap", "pipe", "leak", "supply", "पानी", "नल", "தண்ணீர்", "குடிநீர்", "பைப்", "পানি", "জল", "నీరు", "తాగునీరు", "కుళాయి", "నళం", "ನೀರು", "ಕುಡಿಯುವ ನೀರು", "ಪೈಪ್", "ವಾಟರ್", "വെള്ളം", "കുടിവെള്ളം", "പൈപ്പ്", "ടാപ്പ്"]],
    ["garbage", ["garbage", "trash", "कचरा", "குப்பை", "আবর্জনা", "ময়লা", "చెత్త", "ಕಸ", "ತ್ಯಾಜ್ಯ", "മാലിന്യം", "ചവറ്"]],
    ["streetlight", ["streetlight", "street light", "light", "बत्ती", "விளக்கு", "বাতি", "వీధి దీపం", "ಬೀದಿ ದೀಪ", "തെരുവ് വിളക്ക്"]],
    ["drain", ["drain", "sewage", "नाली", "கழிவுநீர்", "নর্দমা", "మురుగు", "కాలువ", "ಚರಂಡಿ", "ಒಳಚರಂಡಿ", "ഓട", "അഴുക്കുചാൽ"]],
  ];
  return rules.find(([, words]) => words.some((word) => value.includes(word)))?.[0] ?? "other";
}

function normalizeAnswer(text: string): string {
  return text.toLocaleLowerCase().normalize("NFC").replace(/[.,!?;:。？！、]/g, " ").replace(/\s+/g, " ").trim();
}

function isYes(text: string): boolean {
  const value = normalizeAnswer(text);
  if (/\b(?:not|no|never|wrong|incorrect|nahin|nahi)\b/.test(value)
    || ["नहीं", "नही", "नाही", "गलत", "இல்லை", "இல்ல", "வேண்டாம்", "தவறு", "না", "নয়", "ভুল", "కాదు", "కాదండి", "లేదు", "వద్దు", "తప్పు", "ಇಲ್ಲ", "ಅಲ್ಲ", "ತಪ್ಪು", "ഇല്ല", "അല്ല", "തെറ്റ്"].some((word) => value.includes(word))) return false;
  const affirmative = ["yes", "yeah", "yep", "haan", "han", "ha", "ji", "होय", "हो", "बरोबर", "हां", "हाँ", "जी", "ঠিক আছে", "হ্যাঁ", "হ্যা", "ஆம்", "ஆமாம்", "ஆமா", "சரி", "అవును", "అవునండి", "సరే", "ಹೌದು", "ಸರಿ", "അതെ", "ശരി"];
  if (affirmative.some((word) => value === word || value.startsWith(`${word} `))) return true;
  return ["correct", "right", "that is correct", "that is right", "it is correct", "it is right", "that's correct", "that's right", "this is correct", "ಬರೋಬ್ಬರಿ", "ശരിയാണ്"].includes(value);
}

function isNo(text: string): boolean {
  const value = normalizeAnswer(text);
  if (/^(?:no\s+)?(?:.*\s)?(?:not correct|incorrect|wrong|not right|not true|not really)$/.test(value)) return true;
  const negative = ["no", "nope", "wrong", "that's wrong", "that is wrong", "this is wrong", "it's wrong", "it is wrong", "incorrect", "not correct", "it is not correct", "it's not correct", "that is not correct", "that's not correct", "not right", "not true", "nahin", "nahi", "नहीं", "नही", "नाही", "गलत", "இல்லை", "இல்ல", "வேண்டாம்", "தவறு", "না", "নয়", "ভুল", "కాదు", "కాదండి", "లేదు", "వద్దు", "తప్పు", "ಇಲ್ಲ", "ಅಲ್ಲ", "ತಪ್ಪು", "ഇല്ല", "അല്ല", "തെറ്റ്"];
  if (negative.includes(value)) return true;
  return /^(?:no\s+)?(?:no one|nobody)(?:\s+(?:was|were|got))?\s+(?:injured|hurt)$/.test(value)
    || ["no injury", "there was no injury", "ಯಾರಿಗೂ ಗಾಯವಾಗಿಲ್ಲ", "ആർക്കും പരിക്കില്ല"].includes(value);
}

function injuryAnswer(text: string): string | null {
  const value = normalizeAnswer(text);
  const numberWords: Record<string, string> = {
    one: "1", two: "2", three: "3", four: "4", five: "5", six: "6", seven: "7", eight: "8", nine: "9", ten: "10",
  };
  const countMatch = value.match(/^(?:(?:yes|yeah|yep|haan|han|ಹೌದು|അതെ)\s+)?(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:people|persons?|individuals?|ಜನರು|ಜನರಿಗೆ|പേർ)(?:\s+(?:(?:were|was|got|are)\s+)?(?:injured|hurt|ಗಾಯಗೊಂಡರು|പരിക്കേറ്റു))?$/i);
  if (countMatch) {
    const count = numberWords[countMatch[1].toLowerCase()] ?? countMatch[1];
    return `${count} ${count === "1" ? "person" : "people"} injured`;
  }
  if (isYes(value)) return "yes";
  if (isNo(value)) return "no";
  return null;
}

export default function CitizenCall() {
  const [language, setLanguage] = useState<Language>(languages[0]);
  const [autoDetectLanguage, setAutoDetectLanguage] = useState(true);
  const [phase, setPhase] = useState<Phase>("idle");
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
    const pin = { lat, lng: ((lng + 180) % 360 + 360) % 360 - 180 };
    positionRef.current = { ...pin, location_source: "map_pin" };
    setSelectedPin(pin);
    setLocationStatus("attached");
  }, []);

  const clearLocation = () => {
    locationRequest.current++;
    positionRef.current = null;
    setLocationStatus("idle");
    setSelectedPin(null);
    setShowPicker(false);
  };

  const attachLocation = () => {
    if (!navigator.geolocation) {
      setLocationStatus("unavailable");
      return;
    }
    const request = ++locationRequest.current;
    setShowPicker(false);
    setSelectedPin(null);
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
  const categoryRef = useRef<Category>("other");
  const sessionRef = useRef("");
  const languageRef = useRef<Language>(languages[0]);
  const autoDetectRef = useRef(true);
  const listenRef = useRef<(prompt: string) => void>(() => undefined);
  const submitRef = useRef<() => Promise<void>>(async () => undefined);
  // Bumped to cancel queued speech and recordings when the conversation is interrupted.
  const conversationGen = useRef(0);
  const discardRecording = useRef(false);
  const playingAudio = useRef<HTMLAudioElement | null>(null);
  // Verified number for this visit: kept in memory only, never in storage.
  const citizenAuth = useRef<CitizenAuth | null>(null);
  const [verifiedPhone, setVerifiedPhone] = useState("");
  const [citizenToken, setCitizenToken] = useState("");
  const [verifyStage, setVerifyStage] = useState<"phone" | "code">("phone");
  const [phoneInput, setPhoneInput] = useState("");
  const [codeInput, setCodeInput] = useState("");
  const [maskedPhone, setMaskedPhone] = useState("");
  const [devCode, setDevCode] = useState("");
  const [verifyError, setVerifyError] = useState("");
  const [verifyBusy, setVerifyBusy] = useState(false);
  const [resendAt, setResendAt] = useState(0);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (resendAt <= now) return;
    const timer = window.setTimeout(() => setNow(Date.now()), 1000);
    return () => window.clearTimeout(timer);
  }, [resendAt, now]);
  const submittedRef = useRef(false);

  const speak = useCallback((text: string, after?: () => void) => {
    if (!text.trim()) { after?.(); return; }
    window.speechSynthesis.cancel();
    playingAudio.current?.pause();
    const gen = conversationGen.current;
    const browserVoice = () => {
      if (gen !== conversationGen.current) return;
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
      if (gen !== conversationGen.current) return;
      playingAudio.current = audio;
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
          location: placeRef.current, injury: injuryRef.current === "" ? null : injuryRef.current !== "no",
          citizen_text: answer,
        }),
      });
      if (!response.ok) return null;
      const data = (await response.json()) as { reply: string; confidence: number; category?: Category };
      if (nextStep === "place" && data.confidence >= 0.68 && data.category
        && ["pothole", "water", "garbage", "streetlight", "drain", "other"].includes(data.category)) {
        categoryRef.current = data.category;
      }
      return data.confidence >= 0.68 && data.reply.trim() ? data.reply : null;
    } catch { return null; }
  }, []);

  // Stops agent speech, any queued listen, and an open recording (without transcribing it).
  const haltConversation = useCallback(() => {
    conversationGen.current++;
    window.speechSynthesis.cancel();
    playingAudio.current?.pause();
    if (recorder.current?.state === "recording") {
      discardRecording.current = true;
      recorder.current.stop();
    }
  }, []);

  const fileComplaint = useCallback(async (auth: CitizenAuth) => {
    if (submittedRef.current) return; // one filing per conversation, however often it's confirmed
    submittedRef.current = true;
    locationRequest.current++;
    setLocationStatus((status) => status === "loading" ? "idle" : status);
    setPhase("submitting");
    const transcript = `Issue: ${issueRef.current}. Location: ${placeRef.current}. Injury reported: ${injuryRef.current}.`;
    try {
      const response = await fetch(`${API_URL}/complaints`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": `${sessionRef.current}-final`,
          Authorization: `Bearer ${auth.token}`,
        },
        body: JSON.stringify({
          session_id: sessionRef.current,
          caller_phone: "web", // the Core API files it under the verified number
          transcript,
          category: detectCategory(issueRef.current) === "other" ? categoryRef.current : detectCategory(issueRef.current),
          lang: languageRef.current.code,
          place_text: placeRef.current.slice(0, 2000),
          ...positionRef.current,
        }),
      });
      if (response.status === 401) {
        submittedRef.current = false;
        citizenAuth.current = null; setVerifiedPhone("");
        setVerifyStage("phone"); setCodeInput(""); setDevCode("");
        setVerifyError("Your verification has expired. Please verify your number again.");
        setPhase("verifying");
        return;
      }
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

  // The citizen confirmed: file now if their number is verified, otherwise verify first.
  const submitComplaint = useCallback(async () => {
    haltConversation();
    const auth = citizenAuth.current;
    if (auth && auth.expiresAt - Date.now() > 60_000) { await fileComplaint(auth); return; }
    citizenAuth.current = null; setVerifiedPhone("");
    setVerifyError(""); setCodeInput(""); setDevCode("");
    setVerifyStage("phone");
    setPhase("verifying");
    const prompt = languageRef.current.verify;
    setLines((old) => [...old, { role: "agent", text: prompt }]);
    speak(prompt);
  }, [fileComplaint, haltConversation, speak]);

  const apiError = async (response: Response) => {
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") return `${body.detail}.`;
    } catch { /* fall through */ }
    return `Something went wrong (error ${response.status}). Please try again.`;
  };

  const sendCode = async () => {
    setVerifyBusy(true); setVerifyError("");
    try {
      const response = await fetch(`${API_URL}/auth/citizen/otp`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ phone: phoneInput, language: languageRef.current.code }),
      });
      if (!response.ok) { setVerifyError(await apiError(response)); return; }
      const sent = (await response.json()) as { phone: string; resend_after_s: number; dev_code: string | null };
      setMaskedPhone(sent.phone); setDevCode(sent.dev_code ?? ""); setCodeInput("");
      setResendAt(Date.now() + sent.resend_after_s * 1000); setNow(Date.now());
      setVerifyStage("code");
    } catch {
      setVerifyError("Could not reach the service. Check your connection and try again.");
    } finally { setVerifyBusy(false); }
  };

  const verifyAndFile = async () => {
    setVerifyBusy(true); setVerifyError("");
    try {
      const response = await fetch(`${API_URL}/auth/citizen/verify`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ phone: phoneInput, code: codeInput }),
      });
      if (!response.ok) { setVerifyError(await apiError(response)); return; }
      const verified = (await response.json()) as { token: string; phone: string; expires_in_s: number };
      const auth = { token: verified.token, phone: verified.phone, expiresAt: Date.now() + verified.expires_in_s * 1000 };
      citizenAuth.current = auth; setVerifiedPhone(verified.phone); setCitizenToken(auth.token); setDevCode("");
      await fileComplaint(auth);
    } catch {
      setVerifyError("Could not reach the service. Check your connection and try again.");
    } finally { setVerifyBusy(false); }
  };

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
    } else if (currentStep === "injury") {
      const capturedInjury = injuryAnswer(answer);
      if (!capturedInjury) {
        void aiReply("injury", answer).then((reply) => listenRef.current(reply ?? languageRef.current.injury));
        return;
      }
      injuryRef.current = capturedInjury;
      setInjury(injuryRef.current); stepRef.current = "confirm"; setStep("confirm");
      const summary = `${issueRef.current}. ${placeRef.current}. ${injuryRef.current}.`;
      void aiReply("confirm", answer).then((reply) => listenRef.current(reply ?? `${summary} ${languageRef.current.confirm}`));
    } else if (currentStep === "confirm") {
      if (isYes(answer)) void submitRef.current();
      else if (isNo(answer)) {
        issueRef.current = ""; placeRef.current = ""; injuryRef.current = "";
        categoryRef.current = "other";
        setIssue(""); setPlace(""); setInjury(""); stepRef.current = "issue"; setStep("issue");
        void aiReply("issue", answer).then((reply) => listenRef.current(reply ?? languageRef.current.correction));
      } else {
        void aiReply("confirm", answer).then((reply) => listenRef.current(reply ?? languageRef.current.confirm));
      }
    }
  }, [aiReply]);

  const listen = useCallback((prompt: string) => {
    setPhase("listening"); setMessage(prompt); setLines((old) => [...old, { role: "agent", text: prompt }]);
    const gen = conversationGen.current;
    const startRecording = async () => {
      if (gen !== conversationGen.current) return;
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        activeStream.current = stream;
        const recorderInstance = new MediaRecorder(stream);
        recorder.current = recorderInstance;
        const chunks: BlobPart[] = [];
        recorderInstance.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
        const timing = createTurnRecorderTiming(stepRef.current === "issue" || stepRef.current === "place");
        let endReason: ReturnType<typeof timing.observe> = null;
        let startedAt = 0;
        const context = new AudioContext();
        const analyser = context.createAnalyser();
        analyser.fftSize = 1024;
        context.createMediaStreamSource(stream).connect(analyser);
        const samples = new Uint8Array(analyser.fftSize);
        let timer = 0;
        const watchSilence = () => {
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
          window.clearTimeout(timer);
          stream.getTracks().forEach((track) => track.stop()); activeStream.current = null;
          await context.close();
          if (discardRecording.current) { discardRecording.current = false; return; }
          const blob = new Blob(chunks, { type: recorderInstance.mimeType || "audio/webm" });
          if (endReason === "time-limit") { setPhase("error"); setMessage("The recording reached its limit while you were speaking. Tap Continue and try again with a shorter answer."); return; }
          if (endReason === "no-speech" || !blob.size) { setPhase("error"); setMessage("I didn’t hear speech. Tap Continue and try again, speaking closer to the microphone."); return; }
          setPhase("transcribing"); setMessage("I heard you. Transcribing your answer…");
          try {
            const form = new FormData();
            form.append("audio", blob, "answer.webm");
            if (stepRef.current === "place") form.append("context", "bengaluru_location");
            form.append("language", autoDetectRef.current && stepRef.current === "issue" ? "unknown" : languageRef.current.code);
            const response = await fetch(`${SPEECH_AI_URL}/transcribe`, {
              method: "POST", headers: speechHeaders, body: form,
            });
            if (!response.ok) throw new Error(`Speech service returned ${response.status}`);
            const data = (await response.json()) as { text: string; language?: string };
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
        watchSilence();
        stopRecording.current = () => { if (recorderInstance.state !== "inactive") recorderInstance.stop(); };
      } catch (error) {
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
    issueRef.current = ""; placeRef.current = ""; injuryRef.current = ""; categoryRef.current = "other";
    setIssue(""); setPlace(""); setInjury(""); setLines([]); setTicketNumber("");
    sessionRef.current = `web_${crypto.randomUUID()}`;
    stepRef.current = "issue"; setStep("issue");
    if (autoDetectRef.current) listen("");
    else listen(languageRef.current.hello);
  };

  const reset = () => {
    clearLocation();
    haltConversation();
    setVerifyError(""); setVerifyStage("phone"); setCodeInput(""); setDevCode("");
    autoDetectRef.current = true;
    setAutoDetectLanguage(true);
    languageRef.current = languages[0];
    setLanguage(languages[0]);
    setIssue(""); setPlace(""); setInjury(""); setLines([]); setTicketNumber(""); setPhase("idle"); setStep("issue");
    setMessage("Start a voice report to talk with the agent.");
  };

  const continueAfterError = () => {
    if (autoDetectRef.current && stepRef.current === "issue") { listen(""); return; }
    listen(step === "issue" ? languageRef.current.hello : step === "place" ? languageRef.current.place : step === "injury" ? languageRef.current.injury : languageRef.current.confirm);
  };

  const steps: { id: Step; label: string }[] = [
    { id: "issue", label: "Describe the problem" },
    { id: "place", label: "Location" },
    { id: "injury", label: "Safety check" },
    { id: "confirm", label: "Confirm and file" },
  ];
  const currentStepIndex = phase === "idle" ? -1 : phase === "done" ? steps.length : steps.findIndex((item) => item.id === step);
  const injuryLabel = injury === "yes" ? "Yes" : injury === "no" ? "No" : injury;
  const primaryButton = "inline-flex items-center justify-center gap-2 rounded-md bg-navy-800 px-5 py-3 font-semibold text-white shadow-sm hover:bg-navy-900 disabled:cursor-not-allowed disabled:bg-slate-400";
  const secondaryButton = "inline-flex items-center justify-center gap-2 rounded-md border-2 border-navy-800 bg-white px-5 py-2.5 font-semibold text-navy-900 hover:bg-navy-50";

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <div className="mb-6 border-b border-slate-300 pb-6">
        <p className="text-sm font-semibold uppercase tracking-wider text-navy-700">Citizen services</p>
        <h1 className="mt-1 text-3xl font-bold tracking-tight text-navy-950 sm:text-4xl">Report a civic problem</h1>
        <p className="mt-3 max-w-2xl text-lg text-slate-700">
          Speak in your own language. Awaaz Setu will ask what happened, where it is and whether anyone was hurt,
          read your complaint back to you, and give you a ticket number.
        </p>
      </div>

      <section
        aria-labelledby="phone-heading"
        className="mb-6 flex flex-col gap-4 rounded-md border-2 border-navy-200 bg-navy-50 p-5 sm:flex-row sm:items-center sm:justify-between"
      >
        <div>
          <h2 id="phone-heading" className="text-lg font-semibold text-navy-950">
            File a complaint by phone
          </h2>
          <p className="mt-1 max-w-2xl text-slate-700">
            <strong>Call</strong> the number and speak in your language, or <strong>give a missed call</strong>{" "}
            (ring and hang up): we call you back for free and take your complaint.
          </p>
          <p lang="hi" className="mt-1 text-slate-700">
            शिकायत दर्ज करने के लिए कॉल करें या मिस्ड कॉल दें, हम आपको वापस कॉल करेंगे।
          </p>
        </div>
        <a
          href={HELPLINE_TEL}
          className="shrink-0 rounded-lg bg-navy-800 px-5 py-3 text-center text-white hover:bg-navy-900"
        >
          <span className="block text-xs font-medium uppercase tracking-wide text-white/80">Call or missed call</span>
          <span className="block text-2xl font-bold">{HELPLINE}</span>
        </a>
      </section>

      <div role="note" className="mb-6 border-l-4 border-saffron-700 bg-amber-50 px-4 py-3 text-amber-950">
        <strong>Emergency?</strong> If someone is badly hurt or in danger, call <strong>112</strong> now.
        Use this service for civic problems such as roads, water supply, garbage, streetlights and drains.
      </div>

      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <section className="rounded-md border border-slate-200 bg-white shadow-sm" aria-labelledby="complaint-heading">
          <div className="border-b border-slate-200 bg-navy-50 px-5 py-4 sm:px-6">
            <h2 id="complaint-heading" className="text-xl font-semibold text-navy-950">Voice complaint</h2>
            <ol className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4" aria-label="Complaint steps">
              {steps.map((item, index) => {
                const complete = index < currentStepIndex;
                const current = index === currentStepIndex;
                return (
                  <li key={item.id} aria-current={current ? "step" : undefined}
                    className={`flex items-center gap-2 rounded border-b-4 bg-white px-2.5 py-2 text-sm ${complete ? "border-tricolour-green text-slate-800" : current ? "border-saffron font-semibold text-navy-950" : "border-slate-200 text-slate-500"}`}>
                    <span aria-hidden className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold ${complete ? "bg-tricolour-green text-white" : current ? "bg-navy-800 text-white" : "bg-slate-200 text-slate-600"}`}>
                      {complete ? "✓" : index + 1}
                    </span>
                    <span>{item.label}<span className="sr-only">{complete ? " (done)" : current ? " (current step)" : ""}</span></span>
                  </li>
                );
              })}
            </ol>
          </div>

          <div className="p-5 sm:p-6">
            <label htmlFor="language" className="mb-1 block font-semibold text-slate-900">Language</label>
            <p id="language-hint" className="mb-2 text-sm text-slate-600">Choose a language, or let the service detect it from your first answer.</p>
            <select id="language" aria-describedby="language-hint" value={autoDetectLanguage ? "auto" : language.code} disabled={phase === "listening" || phase === "transcribing" || phase === "submitting"}
              onChange={(event) => {
                if (event.target.value === "auto") { autoDetectRef.current = true; setAutoDetectLanguage(true); return; }
                const selected = languages.find((item) => item.code === event.target.value) ?? languages[0];
                languageRef.current = selected; setLanguage(selected); autoDetectRef.current = false; setAutoDetectLanguage(false);
              }}
              className="mb-6 w-full rounded-md border-2 border-slate-400 bg-white px-3 py-2.5 disabled:bg-slate-100 disabled:text-slate-500 sm:max-w-md">
              <option value="auto">Detect automatically from your first answer</option>
              {languages.map((item) => <option key={item.code} value={item.code}>{item.label}</option>)}
            </select>

            <h3 className="mb-2 font-semibold text-slate-900">Conversation</h3>
            <div className="mb-5 max-h-[380px] min-h-44 space-y-3 overflow-y-auto rounded-md border border-slate-200 bg-slate-50 p-4" aria-live="polite">
              {lines.length === 0 && (
                <div className="flex flex-col items-center gap-3 py-6 text-center text-slate-600">
                  <span aria-hidden className="flex h-14 w-14 items-center justify-center rounded-full bg-navy-100 text-navy-800"><MicIcon className="h-7 w-7" /></span>
                  <p className="max-w-sm">Press <strong>Start speaking</strong> and describe the problem. Your conversation will appear here.</p>
                </div>
              )}
              {lines.map((line, index) => <div key={`${index}-${line.role}`} className={`flex ${line.role === "citizen" ? "justify-end" : "justify-start"}`}>
                <div className={`max-w-[88%] rounded-lg px-4 py-3 ${line.role === "citizen" ? "bg-navy-800 text-white" : "border border-slate-200 border-l-4 border-l-saffron bg-white text-slate-900"}`}>
                  <p className="mb-1 text-[11px] font-bold uppercase tracking-wide opacity-75">{line.role === "citizen" ? "You" : "Awaaz Setu"}</p>
                  <p>{line.text}</p>
                </div>
              </div>)}
            </div>

            {phase === "listening" && <div className="mb-4 flex items-center gap-3 rounded-md border border-amber-300 bg-amber-50 p-3 text-amber-950"><span aria-hidden className="relative flex h-3 w-3"><span className="absolute h-full w-full animate-ping rounded-full bg-amber-500 opacity-75" /><span className="relative h-3 w-3 rounded-full bg-amber-600" /></span>Listening… pause when you finish speaking.</div>}
            {phase === "transcribing" && <div className="mb-4 flex items-center gap-3 rounded-md border border-sky-300 bg-sky-50 p-3 text-sky-950"><span aria-hidden className="h-3 w-3 animate-pulse rounded-full bg-sky-600" />Transcribing your answer…</div>}
            {phase === "error" && <div role="alert" className="mb-4 border-l-4 border-rose-700 bg-rose-50 px-4 py-3 text-rose-900">{message}</div>}

            {phase === "done" && (
              <div className="mb-5 rounded-md border-2 border-tricolour-green bg-emerald-50 p-5 text-center">
                <p className="text-xl font-bold text-emerald-950">Complaint registered</p>
                <p className="mt-2 text-slate-700">Your ticket number is</p>
                <p className="mt-1 font-mono text-3xl font-bold tracking-wider text-navy-950">{ticketNumber}</p>
                <p className="mt-2 text-sm text-slate-700">Please note this number. You will need it to follow up on your complaint.</p>
                {verifiedPhone && <p className="mt-1 text-sm text-slate-700">Filed with mobile number {verifiedPhone}.</p>}
              </div>
            )}

            {phase === "verifying" && (
              <section aria-labelledby="verify-heading" className="mb-5 rounded-md border-2 border-navy-200 bg-navy-50 p-5">
                <h3 id="verify-heading" className="text-lg font-semibold text-navy-950">Verify your mobile number to file</h3>
                <p className="mt-1 text-sm text-slate-700">We will send a 6-digit code by SMS. Your number is stored with your complaint so the department can follow up with you.</p>
                {verifyError && <p role="alert" className="mt-3 border-l-4 border-rose-700 bg-rose-50 px-3 py-2 text-sm text-rose-900">{verifyError}</p>}
                {verifyStage === "phone" ? (
                  <form className="mt-4" onSubmit={(event) => { event.preventDefault(); void sendCode(); }}>
                    <label htmlFor="citizen-phone" className="block font-semibold text-slate-900">Mobile number</label>
                    <div className="mt-1 flex max-w-sm">
                      <span aria-hidden className="inline-flex items-center rounded-l-md border-2 border-r-0 border-slate-400 bg-slate-100 px-3 font-semibold text-slate-700">+91</span>
                      <input id="citizen-phone" type="tel" inputMode="numeric" autoComplete="tel-national" required maxLength={16} autoFocus
                        value={phoneInput} onChange={(event) => setPhoneInput(event.target.value)} placeholder="98450 12345"
                        className="w-full min-w-0 rounded-r-md border-2 border-slate-400 bg-white px-3 py-2.5 text-lg tracking-wide" />
                    </div>
                    <button type="submit" disabled={verifyBusy || phoneInput.replace(/\D/g, "").length < 10} className={`${primaryButton} mt-4`}>
                      {verifyBusy ? "Sending code…" : "Send code"}
                    </button>
                  </form>
                ) : (
                  <form className="mt-4" onSubmit={(event) => { event.preventDefault(); void verifyAndFile(); }}>
                    <p className="text-sm text-slate-800">
                      We sent a code to <strong>{maskedPhone}</strong>.{" "}
                      <button type="button" onClick={() => { setVerifyStage("phone"); setVerifyError(""); setDevCode(""); }} className="font-semibold text-navy-700 underline underline-offset-4">Change number</button>
                    </p>
                    {devCode && (
                      <p className="mt-3 rounded border border-dashed border-amber-500 bg-amber-50 px-3 py-2 text-sm text-amber-950">
                        <strong>Test mode:</strong> no SMS is sent. Your code is <span className="font-mono font-bold tracking-wider">{devCode}</span>.
                      </p>
                    )}
                    <label htmlFor="citizen-code" className="mt-4 block font-semibold text-slate-900">6-digit code</label>
                    <input id="citizen-code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]*" maxLength={6} required autoFocus
                      value={codeInput} onChange={(event) => setCodeInput(event.target.value.replace(/\D/g, ""))}
                      className="mt-1 w-44 rounded-md border-2 border-slate-400 bg-white px-3 py-2.5 text-center font-mono text-2xl tracking-[0.4em]" />
                    <div className="mt-4 flex flex-wrap items-center gap-4">
                      <button type="submit" disabled={verifyBusy || codeInput.length !== 6} className={primaryButton}>
                        {verifyBusy ? "Checking…" : "Verify and file complaint"}
                      </button>
                      <button type="button" disabled={verifyBusy || resendAt > now} onClick={() => void sendCode()}
                        className="font-semibold text-navy-700 underline underline-offset-4 disabled:cursor-not-allowed disabled:text-slate-500 disabled:no-underline">
                        {resendAt > now ? `Resend code in ${Math.ceil((resendAt - now) / 1000)} s` : "Resend code"}
                      </button>
                    </div>
                  </form>
                )}
              </section>
            )}

            <div className="flex flex-wrap items-center gap-3">
              {phase === "idle" && <button onClick={begin} className={`${primaryButton} px-6 py-3.5 text-lg`}><MicIcon className="h-5 w-5" />Start speaking</button>}
              {phase === "error" && <button onClick={continueAfterError} className={primaryButton}>Continue conversation</button>}
              {step === "confirm" && phase === "listening" && <button onClick={() => void submitComplaint()} className={primaryButton}>Confirm and register</button>}
              {phase === "submitting" && <button disabled className={primaryButton}>Registering complaint…</button>}
              {phase === "listening" && <button onClick={() => stopRecording.current?.()} className={secondaryButton}>Stop listening</button>}
              {phase === "verifying" && <button onClick={reset} className={secondaryButton}>Cancel report</button>}
              {phase === "done" && <>
                <button onClick={() => speak(languageRef.current.readback(issueRef.current, placeRef.current, injuryRef.current, ticketNumber))} className={secondaryButton}>Repeat complaint aloud</button>
                <button onClick={reset} className={secondaryButton}>Start another report</button>
              </>}
            </div>

            {phase === "done" && ticketId && (
              <ComplaintLocation key={ticketId} apiUrl={API_URL} ticketId={ticketId} token={citizenToken} />
            )}

            {phase !== "idle" && <div className="mt-6 border-t border-slate-200 pt-5">
              <h3 className="mb-2 font-semibold text-slate-900">Your complaint so far</h3>
              <dl className="divide-y divide-slate-200 rounded-md border border-slate-200 text-sm">
                {[
                  ["Problem", issue || "Waiting for your answer"],
                  ["Type of problem", issue ? categoryLabels[detectCategory(issue)] : "Not known yet"],
                  ["Location", place || "Not asked yet"],
                  ["Anyone injured", injuryLabel || "Not asked yet"],
                ].map(([term, value]) => (
                  <div key={term} className="grid gap-1 px-4 py-2.5 sm:grid-cols-[10rem_1fr]">
                    <dt className="font-semibold text-slate-700">{term}</dt>
                    <dd className="text-slate-900">{value}</dd>
                  </div>
                ))}
              </dl>
            </div>}

            {phase !== "idle" && phase !== "submitting" && phase !== "done" && (
              <div className="mt-6 border-t border-slate-200 pt-5 text-sm">
                <h3 className="mb-3 text-base font-semibold text-slate-900">Location details</h3>
                {(step === "injury" || step === "confirm") && (
                  <label className="mb-4 block">
                    <span className="font-semibold text-slate-800">Check or correct the reported place</span>
                    <input
                      value={place}
                      maxLength={2000}
                      onChange={(event) => {
                        placeRef.current = event.target.value;
                        setPlace(event.target.value);
                      }}
                      className="mt-1 block w-full rounded-md border-2 border-slate-400 px-3 py-2"
                    />
                  </label>
                )}
                <p className="mb-2 text-slate-700">Attach your current location or choose the problem location on the map.</p>
                {locationStatus === "attached" || locationStatus === "loading" ? (
                  <button type="button" onClick={clearLocation} className="font-semibold text-navy-700 underline underline-offset-4 hover:text-navy-950">
                    {locationStatus === "attached" ? "Remove attached location" : "Cancel location lookup"}
                  </button>
                ) : (
                  <div className="flex flex-wrap gap-4">
                    <button type="button" onClick={attachLocation} className="inline-flex items-center gap-1.5 font-semibold text-navy-700 underline underline-offset-4 hover:text-navy-950">
                      <PinIcon /> Use my current location
                    </button>
                    <button type="button" onClick={() => setShowPicker((visible) => !visible)} className="font-semibold text-navy-700 underline underline-offset-4 hover:text-navy-950">
                      {showPicker ? "Close map picker" : "Choose on map"}
                    </button>
                  </div>
                )}
                <p role="status" className="mt-2 text-slate-700">
                  {locationStatus === "attached" && (positionRef.current?.location_source === "map_pin" ? "Map location attached." : "Device location attached.")}
                  {locationStatus === "loading" && "Finding your location. You can submit without it."}
                  {locationStatus === "unavailable" && "Location unavailable. You can still file with the spoken place."}
                </p>
                {showPicker && <div className="mt-4">
                  <p className="mb-2 text-slate-700">Select a point on the map. The map pin is approximate; confirm the spoken address too.</p>
                  <TicketMap tickets={[]} compact wardsUrl={`${API_URL}/wards`} onPick={choosePin} selectedPoint={selectedPin} />
                </div>}
              </div>
            )}
          </div>
        </section>

        <aside className="space-y-5 text-sm">
          <section className="rounded-md border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="mb-3 text-base font-semibold text-navy-950">Problems you can report</h2>
            <ul className="space-y-2">
              {Object.entries(categoryLabels).map(([category, label]) => (
                <li key={category} className="flex items-center gap-2.5 text-slate-800">
                  <span aria-hidden className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: categoryColors[category] }} />
                  {label}
                </li>
              ))}
            </ul>
          </section>
          <section className="rounded-md border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="mb-3 text-base font-semibold text-navy-950">How it works</h2>
            <ol className="space-y-3">
              {[
                "Describe the problem in your own words.",
                "Say where it is, with an area or a nearby landmark.",
                "Tell us whether anyone has been hurt.",
                "Hear your complaint read back, confirm it with a code sent to your mobile, and get a ticket number.",
              ].map((text, index) => (
                <li key={text} className="flex gap-3 text-slate-800">
                  <span aria-hidden className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-navy-800 text-xs font-bold text-white">{index + 1}</span>
                  <span>{text}</span>
                </li>
              ))}
            </ol>
          </section>
          <section className="rounded-md border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="mb-2 text-base font-semibold text-navy-950">Your privacy</h2>
            <p className="leading-relaxed text-slate-700">
              Your voice is recorded only while you answer each question, and is sent to the speech service to be
              turned into text. Your complaint is filed only after you confirm it and verify your mobile number,
              which is stored with the complaint so the department can follow up with you.
            </p>
          </section>
        </aside>
      </div>
    </main>
  );
}

function MicIcon({ className = "h-5 w-5" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3M8.5 21h7" />
    </svg>
  );
}

function PinIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z" />
      <circle cx="12" cy="9.5" r="2.5" />
    </svg>
  );
}
