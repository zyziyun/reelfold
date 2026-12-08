// Spending is tracked in yuan (the engine's rate card). A Chinese UI shows yuan; English and French show dollars at
// the engine's fixed rate (shared/create.ts CNY_PER_USD), as Settings › Video generation does.
import { CNY_PER_USD, usdOf, yuan } from '../../../shared/create';
import { getLang } from '../i18n';

export const inYuan = (): boolean => getLang() === 'zh-CN';

/** A yuan amount as this UI shows money: "¥53" in Chinese, "$7.46" otherwise. */
export function money(cny: number | null | undefined): string {
  return inYuan() ? yuan(cny) : usdOf(cny);
}

/** Budget choices in yuan: round yuan in Chinese, round dollars otherwise (stored in yuan at CNY_PER_USD). */
export function budgetChoices(cny: number[], usd: number[]): number[] {
  return inYuan() ? cny : usd.map((d) => Math.round(d * CNY_PER_USD * 100) / 100);
}
