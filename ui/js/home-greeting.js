const GREETINGS = [
  { until: 5, phrases: ["Madrugando por aí?", "Uma ideia de madrugada?", "O que está na sua cabeça?"] },
  { until: 12, phrases: ["Bom dia!", "Por onde começamos hoje?", "Tem alguma ideia para hoje?"] },
  { until: 18, phrases: ["Boa tarde!", "Como vai a sua tarde?", "Uma pausa para pensar?"] },
  { until: 24, phrases: ["Boa noite!", "Como foi o seu dia?", "Quer organizar as ideias?"] },
];

const NAME_FIELD = /^[ \t]*(?:[-*+][ \t]+)?(?:\*\*nome\*\*[ \t]*:|\*\*nome[ \t]*:\*\*|__nome__[ \t]*:|__nome[ \t]*:__|nome[ \t]*:)[ \t]*(.*)$/iu;

export function nameFromCore(content) {
  if (typeof content !== "string") return "";
  let fence = "";
  for (const line of content.replace(/<!--[\s\S]*?(?:-->|$)/g, "").split(/\r?\n/)) {
    const marker = line.trim().match(/^(`{3,}|~{3,})(.*)$/);
    if (marker) {
      if (!fence) fence = marker[1];
      else if (marker[1].startsWith(fence) && !marker[2]) fence = "";
      continue;
    }
    if (fence) continue;
    const field = line.match(NAME_FIELD);
    if (!field) continue;
    const value = field[1].trim().replace(/^(\*\*|__)(.*?)\1$/u, "$2").trim().replace(/\s+/g, " ").normalize("NFC");
    return value.length <= 64 && /^[\p{L}\p{N}][\p{L}\p{M}\p{N}.'’ -]*$/u.test(value) && /\p{L}/u.test(value) ? value : "";
  }
  return "";
}

export function greetingAt(hour, variant, name = "") {
  const { phrases } = GREETINGS.find(({ until }) => hour < until);
  const phrase = phrases[variant % phrases.length];
  return name ? phrase.slice(0, -1) + ", " + name + phrase.at(-1) : phrase;
}
