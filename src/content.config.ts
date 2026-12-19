import { defineCollection, z } from 'astro:content';
import { glob } from 'astro/loaders';

const fragmentSchema = z.object({
  id: z.string(),
  title: z.string(),
  status: z.enum(['pd', 'ref']),
  composer: z.string().optional(),
  deathYear: z.number().int().optional(),
  year: z.string().optional(),
  note: z.string().optional(),
  audio: z.string().optional(),
  /** score source under scores/ (ABC), for `pd` fragments only (checked) */
  score: z.string().optional(),
});

const lessons = defineCollection({
  loader: glob({ pattern: '**/*.{md,mdx}', base: './src/content/lessons' }),
  schema: z.object({
    level: z.number().int().min(1).max(44),
    act: z.number().int().min(1).max(6),
    actTitle: z.string(),
    title: z.string(),
    question: z.string(),
    answer: z.string(),
    takeaway: z.string(),
    bones: z.array(z.enum(['频率比决定协和', '张力与解决', '重复与变化', '各占各的位置'])),
    conceptsTaught: z.array(z.string()).min(1),
    conceptsUsed: z.array(z.string()),
    fragments: z.array(fragmentSchema),
    draft: z.boolean().default(false),
  }),
});

export const collections = { lessons };
