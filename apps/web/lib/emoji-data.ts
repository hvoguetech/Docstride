/**
 * The emoji the picker offers, by category, each with words to search by. Hand-picked (no emoji package in
 * the app): the common set people react with, not the whole Unicode list.
 */
export type EmojiEntry = [emoji: string, keywords: string];
export type EmojiCategory = { id: string; label: string; emojis: EmojiEntry[] };

export const DEFAULT_FREQUENT = ['👍', '✅', '👌', '🙏', '😂', '❤️', '👀', '🙂', '😃', '😄', '😀', '🤔', '😅', '⚠️', '😕', '❌', '🙌', '🎉'];

export const EMOJI_CATEGORIES: EmojiCategory[] = [
  {
    id: 'smileys', label: 'Smileys & People', emojis: [
      ['😀', 'grinning smile happy'], ['😃', 'smiley happy joy'], ['😄', 'smile happy laugh'], ['😁', 'grin beaming'],
      ['😆', 'laughing satisfied'], ['😅', 'sweat smile relief'], ['🤣', 'rofl rolling laughing'], ['😂', 'joy tears laughing lol'],
      ['🙂', 'slightly smiling'], ['🙃', 'upside down'], ['🫠', 'melting'], ['😉', 'wink'], ['😊', 'blush happy'],
      ['😇', 'innocent halo angel'], ['🥰', 'love hearts adore'], ['😍', 'heart eyes love'], ['🤩', 'star struck wow'],
      ['😘', 'kiss blow'], ['😗', 'kissing'], ['☺️', 'relaxed smiling'], ['😚', 'kissing closed eyes'], ['😙', 'kissing smiling'],
      ['🥲', 'smiling tear'], ['😋', 'yum delicious'], ['😛', 'tongue'], ['😜', 'wink tongue crazy'], ['🤪', 'zany crazy'],
      ['😝', 'squinting tongue'], ['🤑', 'money mouth rich'], ['🤗', 'hug hugging'], ['🤭', 'hand over mouth oops'],
      ['🫢', 'open eyes hand mouth gasp'], ['🫣', 'peeking'], ['🤫', 'shush quiet'], ['🤔', 'thinking hmm'], ['🫡', 'salute'],
      ['🤐', 'zipper mouth secret'], ['🤨', 'raised eyebrow skeptical'], ['😐', 'neutral'], ['😑', 'expressionless'],
      ['😶', 'no mouth speechless'], ['🫥', 'dotted line invisible'], ['😏', 'smirk'], ['😒', 'unamused'], ['🙄', 'eye roll'],
      ['😬', 'grimace awkward'], ['😮‍💨', 'exhale sigh relief'], ['🤥', 'lying'], ['😌', 'relieved'], ['😔', 'pensive sad'],
      ['😪', 'sleepy'], ['🤤', 'drool'], ['😴', 'sleeping tired'], ['😷', 'mask sick'], ['🤒', 'thermometer sick'],
      ['🤕', 'bandage hurt'], ['🤢', 'nauseated'], ['🤮', 'vomit'], ['🥵', 'hot'], ['🥶', 'cold freezing'], ['🥴', 'woozy'],
      ['😵', 'dizzy'], ['🤯', 'mind blown exploding'], ['🤠', 'cowboy'], ['🥳', 'party celebrate'], ['🥸', 'disguise'],
      ['😎', 'cool sunglasses'], ['🤓', 'nerd'], ['🧐', 'monocle inspect'], ['😕', 'confused'], ['🫤', 'diagonal mouth meh'],
      ['😟', 'worried'], ['🙁', 'frown'], ['😮', 'open mouth surprised'], ['😯', 'hushed'], ['😲', 'astonished shocked'],
      ['😳', 'flushed embarrassed'], ['🥺', 'pleading please'], ['🥹', 'holding back tears'], ['😦', 'frowning'],
      ['😧', 'anguished'], ['😨', 'fearful scared'], ['😰', 'anxious sweat'], ['😥', 'sad relieved'], ['😢', 'cry sad'],
      ['😭', 'sob crying'], ['😱', 'scream'], ['😖', 'confounded'], ['😣', 'persevere'], ['😞', 'disappointed'],
      ['😓', 'downcast sweat'], ['😩', 'weary'], ['😫', 'tired'], ['🥱', 'yawn bored'], ['😤', 'triumph huff'],
      ['😡', 'angry pout rage'], ['😠', 'angry mad'], ['🤬', 'cursing swearing'], ['😈', 'devil smiling'], ['💀', 'skull dead'],
      ['💩', 'poop'], ['🤡', 'clown'], ['👻', 'ghost'], ['👽', 'alien'], ['🤖', 'robot bot agent'], ['😺', 'cat smile'],
    ],
  },
  {
    id: 'gestures', label: 'Gestures & Body', emojis: [
      ['👍', 'thumbs up yes +1 approve like'], ['👎', 'thumbs down no -1 dislike'], ['👌', 'ok okay perfect'],
      ['🤌', 'pinched fingers'], ['✌️', 'victory peace'], ['🤞', 'crossed fingers luck'], ['🫰', 'hand index thumb crossed'],
      ['🤟', 'love you'], ['🤘', 'rock on horns'], ['🤙', 'call me'], ['👈', 'point left'], ['👉', 'point right'],
      ['👆', 'point up'], ['👇', 'point down'], ['☝️', 'index up'], ['✋', 'raised hand stop'], ['🤚', 'raised back hand'],
      ['🖐️', 'hand fingers splayed'], ['🖖', 'vulcan'], ['👋', 'wave hello bye'], ['🫶', 'heart hands'], ['👏', 'clap applause'],
      ['🙌', 'raising hands hooray celebrate'], ['👐', 'open hands'], ['🤲', 'palms up'], ['🤝', 'handshake deal agree'],
      ['🙏', 'pray please thanks'], ['✍️', 'writing'], ['💪', 'muscle strong flex'], ['🦾', 'mechanical arm'],
      ['🧠', 'brain smart'], ['👀', 'eyes looking watching'], ['👁️', 'eye'], ['👂', 'ear listen'], ['🫡', 'salute respect'],
      ['🙋', 'raising hand question'], ['🙅', 'no gesture'], ['🙆', 'ok gesture'], ['🤷', 'shrug dunno'], ['🤦', 'facepalm'],
      ['💁', 'tipping hand'], ['🙇', 'bow'], ['🏃', 'running'], ['🚶', 'walking'], ['🧑‍💻', 'technologist developer coder'],
      ['👩‍💻', 'woman developer'], ['👨‍💻', 'man developer'], ['🧑‍🔧', 'mechanic fix'], ['🕵️', 'detective investigate'],
    ],
  },
  {
    id: 'symbols', label: 'Hearts & Symbols', emojis: [
      ['❤️', 'heart love red'], ['🧡', 'orange heart'], ['💛', 'yellow heart'], ['💚', 'green heart'], ['💙', 'blue heart'],
      ['💜', 'purple heart'], ['🖤', 'black heart'], ['🤍', 'white heart'], ['💔', 'broken heart'], ['❤️‍🔥', 'heart on fire'],
      ['💯', 'hundred 100 perfect'], ['✅', 'check done yes complete'], ['☑️', 'check box'], ['✔️', 'check mark'],
      ['❌', 'cross x no wrong'], ['❎', 'cross mark button'], ['⚠️', 'warning caution'], ['🚫', 'prohibited no'],
      ['⛔', 'no entry stop'], ['❗', 'exclamation important'], ['❓', 'question'], ['‼️', 'double exclamation'],
      ['⁉️', 'exclamation question'], ['💤', 'zzz sleep'], ['💥', 'boom collision'], ['💫', 'dizzy star'], ['💬', 'speech comment'],
      ['💭', 'thought'], ['🔥', 'fire hot lit'], ['✨', 'sparkles new shiny'], ['⭐', 'star'], ['🌟', 'glowing star'],
      ['⚡', 'lightning fast zap'], ['🎯', 'target bullseye goal'], ['🔴', 'red circle'], ['🟠', 'orange circle'],
      ['🟡', 'yellow circle'], ['🟢', 'green circle'], ['🔵', 'blue circle'], ['🟣', 'purple circle'], ['⚪', 'white circle'],
      ['⚫', 'black circle'], ['➕', 'plus add'], ['➖', 'minus'], ['➡️', 'right arrow'], ['⬅️', 'left arrow'], ['⬆️', 'up arrow'],
      ['⬇️', 'down arrow'], ['🔁', 'repeat loop'], ['🔄', 'refresh sync'], ['♻️', 'recycle'], ['🆕', 'new'], ['🆗', 'ok button'],
      ['🆘', 'sos help'], ['🔒', 'lock locked'], ['🔓', 'unlocked'], ['🔑', 'key'], ['🏁', 'finish flag'], ['🚩', 'red flag'],
    ],
  },
  {
    id: 'objects', label: 'Work & Objects', emojis: [
      ['🎉', 'tada party celebrate'], ['🎊', 'confetti'], ['🥂', 'cheers'], ['🏆', 'trophy win'], ['🥇', 'gold medal first'],
      ['🚀', 'rocket ship launch'], ['🛠️', 'tools fix'], ['🔧', 'wrench fix'], ['🔨', 'hammer build'], ['⚙️', 'gear settings'],
      ['🐛', 'bug'], ['🐞', 'ladybug bug'], ['🧪', 'test experiment'], ['🔬', 'microscope research'], ['💡', 'idea bulb'],
      ['📌', 'pin'], ['📍', 'location pin'], ['📎', 'paperclip attach'], ['📝', 'memo note write'], ['📄', 'document page'],
      ['📋', 'clipboard'], ['📊', 'chart bar'], ['📈', 'chart up growth'], ['📉', 'chart down'], ['📅', 'calendar date'],
      ['⏰', 'alarm clock'], ['⏳', 'hourglass waiting'], ['⌛', 'hourglass done'], ['🕐', 'clock time'], ['📦', 'package ship'],
      ['📣', 'megaphone announce'], ['🔔', 'bell notification'], ['🔕', 'mute bell'], ['📧', 'email'], ['💻', 'laptop computer'],
      ['🖥️', 'desktop'], ['📱', 'phone mobile'], ['⌨️', 'keyboard'], ['🖱️', 'mouse'], ['💾', 'save floppy'], ['🗂️', 'folders'],
      ['🗑️', 'trash delete'], ['🔍', 'search find'], ['🔗', 'link'], ['🧩', 'puzzle piece'], ['🏗️', 'construction build'],
      ['🚧', 'under construction wip'], ['🚨', 'alert siren urgent'], ['☕', 'coffee break'], ['🍕', 'pizza'], ['🍺', 'beer'],
      ['🎂', 'birthday cake'], ['🎁', 'gift present'], ['🎈', 'balloon'], ['🌈', 'rainbow'], ['☀️', 'sun'], ['🌧️', 'rain'],
      ['❄️', 'snow cold'], ['🌱', 'seedling grow'], ['🌍', 'world earth globe'], ['🐢', 'turtle slow'], ['🐇', 'rabbit fast'],
      ['🦄', 'unicorn'], ['🐶', 'dog'], ['🐱', 'cat'], ['🦊', 'fox'], ['🐼', 'panda'], ['🐙', 'octopus'], ['🦖', 'dinosaur'],
    ],
  },
];

const ALL: EmojiEntry[] = EMOJI_CATEGORIES.flatMap((c) => c.emojis);

export function searchEmoji(query: string): string[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  const seen = new Set<string>();
  const out: string[] = [];
  for (const [e, k] of ALL) {
    if (!seen.has(e) && k.split(' ').some((w) => w.startsWith(q))) { seen.add(e); out.push(e); }
  }
  for (const [e, k] of ALL) {
    if (!seen.has(e) && k.includes(q)) { seen.add(e); out.push(e); }
  }
  return out;
}

const FREQ_KEY = 'emoji.frequent';
/** Your most used reactions first (kept in this browser), topped up with the defaults. */
export function frequentEmoji(): string[] {
  try {
    const counts: Record<string, number> = JSON.parse(localStorage.getItem(FREQ_KEY) || '{}');
    const mine = Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([e]) => e);
    return [...new Set([...mine, ...DEFAULT_FREQUENT])].slice(0, 18);
  } catch {
    return DEFAULT_FREQUENT;
  }
}
export function noteEmojiUsed(e: string): void {
  try {
    const counts: Record<string, number> = JSON.parse(localStorage.getItem(FREQ_KEY) || '{}');
    counts[e] = (counts[e] ?? 0) + 1;
    localStorage.setItem(FREQ_KEY, JSON.stringify(counts));
  } catch { /* storage off */ }
}
