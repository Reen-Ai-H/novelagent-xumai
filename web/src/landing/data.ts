// 首页用的示例数据：直接取自 server/demo/hongloumeng.json，与书架里那本示例是同一份拆解结果。
// 首页的每一个图形都由这份真实数据画出，不另造演示数字。
import seedText from "../../../server/demo/hongloumeng.json?raw";
import type { Act, Character, Foreshadowing, Plotline, Relationship, StoryEvent } from "../api";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const seed: any = JSON.parse(seedText);

interface SeedChapter { title: string; words: number; tension: number; summary: string; characters: string[] }
interface SeedCard { kind: string; [key: string]: unknown }

const cards = seed.cards as SeedCard[];
const of = <T>(kind: string) => cards.filter((c) => c.kind === kind) as unknown as T[];

export const DEMO_ID = seed.book.id as string;
export const demo = {
  title: "红楼梦",
  fullTitle: seed.book.title as string,
  author: seed.book.author as string,
  logline: seed.overview.logline as string,
  synopsis: seed.overview.synopsis as string,
  acts: seed.overview.acts as Act[],
  chapters: seed.chapters as SeedChapter[],
  characters: of<Character>("character").sort((a, b) => b.importance - a.importance),
  relationships: of<Relationship>("relationship"),
  plotlines: of<Plotline>("plotline"),
  events: of<StoryEvent>("event"),
  foreshadowings: of<Foreshadowing>("foreshadowing"),
  settings: of<SeedCard>("setting"),
};

export const demoStats = {
  chapters: demo.chapters.length,
  words: demo.chapters.reduce((s, c) => s + c.words, 0),
  characters: demo.characters.length,
  relationships: demo.relationships.length,
  plotlines: demo.plotlines.length,
  events: demo.events.length,
  foreshadowings: demo.foreshadowings.length,
  settings: demo.settings.length,
  peak: demo.chapters.reduce((best, c, i) => (c.tension > demo.chapters[best].tension ? i : best), 0) + 1,
};

const CN = "〇一二三四五六七八九";
/** 1..99 → 一..九十九（回目用）。 */
export function cnNum(n: number): string {
  if (n < 10) return CN[n];
  const tens = Math.floor(n / 10), ones = n % 10;
  return `${tens > 1 ? CN[tens] : ""}十${ones ? CN[ones] : ""}`;
}

/** 只保留汉字，作为漂浮文字粒子的字库。 */
export const hanzi = (text: string) => [...text].filter((ch) => /\p{Script=Han}/u.test(ch));
