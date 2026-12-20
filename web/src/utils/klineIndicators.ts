import { registerIndicator, type KLineData } from 'klinecharts';

let registered = false;

/**
 * Register CSN100A custom A-share technical indicators on KLineChart v10:
 * 1. ENE: Dual-preset orbital bands — Index-adapted (10, 5, 5) & Eastmoney default (10, 11, 9)
 * 2. ENE_DEV: Sub-pane percentage deviation from ENE midline (for users preferring sub-pane view)
 * 3. RSI_CN: Exact Eastmoney/TDX Wilder recursive SMA(X, N, 1) RSI(6, 12, 24, 14)
 */
export function registerCsnIndicators(): void {
  if (registered) return;
  registered = true;

  // 1. ENE Orbital Bands (Main chart price overlay)
  registerIndicator<{ upper?: number; mid?: number; lower?: number }, number>({
    name: 'ENE',
    shortName: 'ENE',
    series: 'price',
    precision: 2,
    calcParams: [10, 5, 5],
    figures: [
      { key: 'upper', title: 'UPPER: ', type: 'line' },
      { key: 'mid', title: 'ENE: ', type: 'line' },
      { key: 'lower', title: 'LOWER: ', type: 'line' },
    ],
    styles: {
      lines: [
        { color: '#EF4444', size: 1.2, style: 'solid' },
        { color: '#F59E0B', size: 1.2, style: 'dashed' },
        { color: '#10B981', size: 1.2, style: 'solid' },
      ],
    },
    calc: (dataList: KLineData[], indicator) => {
      const [n = 10, m1 = 5, m2 = 5] = indicator.calcParams;
      let sum = 0;
      return dataList.map((k, i) => {
        sum += k.close;
        if (i >= n) {
          sum -= dataList[i - n].close;
        }
        if (i < n - 1) return {};
        const ma = sum / n;
        const upper = (1 + m1 / 100) * ma;
        const lower = (1 - m2 / 100) * ma;
        const mid = (upper + lower) / 2;
        return { upper, mid, lower };
      });
    },
  });

  // 2. ENE Deviation % Sub-pane Indicator (Section 5.2)
  registerIndicator<{ dev?: number; zero?: number }, number>({
    name: 'ENE_DEV',
    shortName: 'ENE偏离%',
    series: 'normal',
    precision: 2,
    calcParams: [10, 5, 5],
    figures: [
      { key: 'dev', title: '偏离%: ', type: 'line' },
      { key: 'zero', title: '0轴: ', type: 'line' },
    ],
    styles: {
      lines: [
        { color: '#38BDF8', size: 1.5, style: 'solid' },
        { color: '#64748B', size: 1, style: 'dashed' },
      ],
    },
    calc: (dataList: KLineData[], indicator) => {
      const [n = 10, m1 = 5, m2 = 5] = indicator.calcParams;
      let sum = 0;
      return dataList.map((k, i) => {
        sum += k.close;
        if (i >= n) sum -= dataList[i - n].close;
        if (i < n - 1) return { zero: 0 };
        const ma = sum / n;
        const upper = (1 + m1 / 100) * ma;
        const lower = (1 - m2 / 100) * ma;
        const mid = (upper + lower) / 2;
        const dev = mid > 0 ? ((k.close - mid) / mid) * 100 : 0;
        return { dev, zero: 0 };
      });
    },
  });

  // 3. Exact Eastmoney/TDX Wilder Recursive RSI(6, 12, 24, 14)
  registerIndicator<{ rsi6?: number; rsi12?: number; rsi24?: number; rsi14?: number }, number>({
    name: 'RSI_CN',
    shortName: 'RSI',
    series: 'normal',
    precision: 2,
    minValue: 0,
    maxValue: 100,
    calcParams: [6, 12, 24, 14],
    figures: [
      { key: 'rsi6', title: 'RSI6: ', type: 'line' },
      { key: 'rsi12', title: 'RSI12: ', type: 'line' },
      { key: 'rsi24', title: 'RSI24: ', type: 'line' },
      { key: 'rsi14', title: 'RSI14: ', type: 'line' },
    ],
    styles: {
      lines: [
        { color: '#F59E0B', size: 1.2, style: 'solid' },
        { color: '#38BDF8', size: 1.2, style: 'solid' },
        { color: '#EC4899', size: 1.1, style: 'solid' },
        { color: '#EF4444', size: 1.4, style: 'dashed' },
      ],
    },
    calc: (dataList: KLineData[], indicator) => {
      const periods = indicator.calcParams.length === 4 ? indicator.calcParams : [6, 12, 24, 14];
      const nLen = dataList.length;
      const gains = new Array<number>(nLen).fill(0);
      const absChg = new Array<number>(nLen).fill(0);
      for (let i = 1; i < nLen; i++) {
        const diff = dataList[i].close - dataList[i - 1].close;
        gains[i] = Math.max(diff, 0);
        absChg[i] = Math.abs(diff);
      }

      const calcOne = (p: number): Array<number | undefined> => {
        const out = new Array<number | undefined>(nLen).fill(undefined);
        if (nLen === 0) return out;
        let avgGain = gains[0];
        let avgAbs = absChg[0];
        const w = 1 / p;
        for (let i = 1; i < nLen; i++) {
          avgGain = w * gains[i] + (1 - w) * avgGain;
          avgAbs = w * absChg[i] + (1 - w) * avgAbs;
          if (i >= p) {
            out[i] = avgAbs <= 1e-12 ? 50 : (avgGain / avgAbs) * 100;
          }
        }
        return out;
      };

      const r6 = calcOne(periods[0]);
      const r12 = calcOne(periods[1]);
      const r24 = calcOne(periods[2]);
      const r14 = calcOne(periods[3]);

      return dataList.map((_, i) => ({
        rsi6: r6[i],
        rsi12: r12[i],
        rsi24: r24[i],
        rsi14: r14[i],
      }));
    },
  });
}
