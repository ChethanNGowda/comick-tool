export type ComixChapterInput = {
  id: string;
  number: string;
  title: string;
  language: string;
  group: string;
  release_date: string;
  url: string;
  page_count: null;
};

export type ComixPayload = {
  source: "comix";
  title: { name: string; url: string };
  complete: boolean;
  chapters: ComixChapterInput[];
};

export function parseComixChapterRows(text: string): ComixChapterInput[];
export function buildComixPayload(input: {
  title: string;
  url: string;
  rows: string;
  complete: boolean;
}): ComixPayload;
