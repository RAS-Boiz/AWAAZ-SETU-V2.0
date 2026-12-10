const affirmative = new Set([
  "yes", "yeah", "yep", "correct", "right", "haan", "han", "ha", "ji",
  "yes please", "yes that is correct", "yes that's correct", "that is correct", "that's correct",
  "होय", "हो", "बरोबर", "हां", "हाँ", "जी", "ठीक है", "হ্যাঁ", "হ্যা", "ঠিক আছে",
  "ஆம்", "ஆமாம்", "ஆமா", "சரி", "అవును", "అవునండి", "సరే",
]);

const negative = new Set([
  "no", "nope", "wrong", "incorrect", "not correct", "it is not correct", "no it is not correct",
  "that's not correct", "nahin", "nahi",
  "नहीं", "नही", "नाही", "இல்லை", "இல்ல", "வேண்டாம்", "না", "নয়", "కాదు", "కాదండి", "లేదు", "వద్దు",
]);

export function confirmationAnswer(text: string): "yes" | "no" | null {
  const chunks = text.toLocaleLowerCase().normalize("NFC").replace(/’/g, "'")
    .split(/[.,!?;:。？！、।]+/u).map((part) => part.replace(/\s+/g, " ").trim()).filter(Boolean);
  if (!chunks.length) return null;
  if (chunks.every((part) => negative.has(part))) return "no";
  if (chunks.every((part) => affirmative.has(part) || part.split(" ").every((word) => affirmative.has(word)))) {
    return "yes";
  }
  return null;
}

export function injuryAnswer(text: string): "yes" | "no" | null {
  const direct = confirmationAnswer(text);
  if (direct) return direct;
  if (/\b(?:no one|nobody|none) (?:was |were |got )?(?:injured|hurt)\b/i.test(text)) return "no";
  if (/^\s*(?:yes[,. ]+)?(?:(?:one|two|three|four|five|six|seven|eight|nine|\d+)\s+)+(?:people|persons?)\s+(?:was |were |got )?(?:injured|hurt)\b/i.test(text)) {
    return "yes";
  }
  return null;
}

export function injuryQuestionAnswer(text: string): "yes" | "no" | null {
  const explicit = injuryAnswer(text);
  if (explicit) return explicit;
  const count = text.trim().match(
    /^(?:about\s+)?(zero|one|two|three|four|five|six|seven|eight|nine|ten|\d+)\s+(?:people|persons?)[.!]?$/i,
  )?.[1]?.toLowerCase();
  if (!count) return null;
  return count === "zero" || /^0+$/.test(count) ? "no" : "yes";
}

export function correctedPlace(text: string, currentPlace: string): string | null {
  const answer = text.replace(/’/g, "'");
  const change = answer.match(
    /^(?:no[,. ]+)?(?:it is|it's) not ([^.!?]+)[.!?]\s*(?:it is|it's)\s+(.+)$/i,
  );
  const normalized = (value: string) => value.toLocaleLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu, " ").trim();
  if (change && normalized(change[1]) && normalized(currentPlace).includes(normalized(change[1]))) {
    return change[2].trim();
  }
  const explicit = answer.match(/^(?:no[,. ]+)?the (?:place|location) is\s+(.+)$/i)?.[1]?.trim();
  return explicit && !/^not\b/i.test(explicit) ? explicit : null;
}
