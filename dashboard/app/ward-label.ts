export type WardIdentity = {
  corporation: string;
  number: number;
  name: string;
  name_kn: string;
};

export function wardLabel(ward: WardIdentity) {
  return `Ward ${ward.number} · ${ward.name} · Bengaluru ${ward.corporation}`;
}

export function wardStatusLabel(ward?: WardIdentity | null, suggested: WardIdentity[] = []) {
  if (ward) return wardLabel(ward);
  if (!suggested.length) return "Ward verification needed";
  const label = suggested.length === 1 ? "Suggested ward" : "Possible wards";
  return `${label}: ${suggested.map(wardLabel).join("; ")} · Verification needed`;
}
