import { useMemo, useState } from 'react';
import { BarChart3, Search } from 'lucide-react';
import type { ConstituentItem, SectorAttribution } from '../types';
import { dirClass, fmtNum, fmtSigned } from '../utils/format';

interface ConstituentsPanelProps {
  sectors: SectorAttribution[];
  items: ConstituentItem[];
  compact?: boolean;
  onOpenFull?: () => void;
}

type SortKey = 'point_contribution' | 'current_weight' | 'change_pct' | 'dividend_yield' | 'pe_ttm' | 'purity';

export function ConstituentsPanel({ sectors, items, compact = false, onOpenFull }: ConstituentsPanelProps) {
  const [selectedSector, setSelectedSector] = useState<string>('ALL');
  const [query, setQuery] = useState('');
  const [sortBy, setSortBy] = useState<SortKey>('point_contribution');

  const maxAbsContrib = useMemo(
    () => Math.max(...sectors.map((s) => Math.abs(s.point_contribution)), 0.1),
    [sectors]
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = items.filter((item) => {
      if (selectedSector !== 'ALL' && item.sector !== selectedSector) return false;
      if (q) {
        return (
          item.code.includes(q) ||
          item.name.toLowerCase().includes(q) ||
          item.sub_segment.toLowerCase().includes(q) ||
          item.csi_l2.toLowerCase().includes(q)
        );
      }
      return true;
    });

    return [...list].sort((a, b) => {
      if (sortBy === 'point_contribution') {
        return Math.abs(b.point_contribution) - Math.abs(a.point_contribution);
      }
      if (sortBy === 'pe_ttm') {
        return a.pe_ttm - b.pe_ttm;
      }
      return b[sortBy] - a[sortBy];
    });
  }, [items, selectedSector, query, sortBy]);

  const displayed = compact ? filtered.slice(0, 12) : filtered;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {/* Seven Sector Contribution Card */}
      <section className="panel" id="sector-contribution-panel">
        <div className="panel-header">
          <h2 className="panel-title">
            <BarChart3 size={15} color="var(--accent)" />
            七大赛道点数贡献与权重
          </h2>
          {selectedSector !== 'ALL' && (
            <button
              type="button"
              className="pill-btn active"
              onClick={() => setSelectedSector('ALL')}
            >
              清除筛选 ({selectedSector})
            </button>
          )}
        </div>

        <div className="sector-list">
          {sectors.map((sec) => {
            const widthPct = Math.max((Math.abs(sec.point_contribution) / maxAbsContrib) * 100, 3);
            const isUp = sec.point_contribution >= 0;
            const isSelected = selectedSector === sec.sector;
            return (
              <div
                key={sec.sector}
                className={`sector-row ${isSelected ? 'selected' : ''}`}
                onClick={() => setSelectedSector(isSelected ? 'ALL' : sec.sector)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    setSelectedSector(isSelected ? 'ALL' : sec.sector);
                  }
                }}
              >
                <div className="sector-label">
                  <span className="sector-dot" style={{ backgroundColor: sec.color }} />
                  <span>
                    {sec.sector} {sec.name}
                  </span>
                </div>
                <div className="sector-bar-track" title={`目标权重 ${sec.target_weight}% · 实际 ${sec.current_weight}%`}>
                  <div
                    className="sector-bar-fill"
                    style={{
                      width: `${widthPct}%`,
                      backgroundColor: isUp ? 'var(--up)' : 'var(--down)',
                    }}
                  />
                </div>
                <span className={`num ${dirClass(sec.point_contribution)}`} style={{ textAlign: 'right', fontWeight: 700 }}>
                  {fmtSigned(sec.point_contribution, 2)}点
                </span>
                <span className="num" style={{ textAlign: 'right', color: 'var(--text-secondary)', fontSize: 11 }}>
                  {fmtNum(sec.current_weight, 1)}%
                </span>
              </div>
            );
          })}
        </div>
      </section>

      {/* 100 Constituents Breakdown Table */}
      <section className="panel" id="constituents-table-panel">
        <div className="panel-header">
          <h2 className="panel-title">成分股明细（{filtered.length} / 100只）</h2>
          {compact && onOpenFull && (
            <button type="button" className="pill-btn active" onClick={onOpenFull}>
              查看全部100只
            </button>
          )}
        </div>

        <div className="filter-toolbar">
          <div className="filter-top">
            <div style={{ position: 'relative', flex: 1, display: 'flex', alignItems: 'center' }}>
              <Search
                size={13}
                style={{ position: 'absolute', left: 10, color: 'var(--text-muted)', pointerEvents: 'none' }}
              />
              <input
                id="input-constituent-search"
                type="search"
                className="search-input"
                style={{ paddingLeft: 28, width: '100%' }}
                placeholder="搜代码 / 名称 / 细分环节..."
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>
            <select
              id="select-constituent-sort"
              className="sort-select"
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as SortKey)}
              aria-label="成分股排序"
            >
              <option value="point_contribution">按点数贡献</option>
              <option value="current_weight">按当前权重</option>
              <option value="change_pct">按日涨跌幅</option>
              <option value="dividend_yield">按股息率</option>
              <option value="pe_ttm">按PE(低→高)</option>
              <option value="purity">按业务纯度</option>
            </select>
          </div>

          <div className="chip-scroll">
            <button
              type="button"
              className={`pill-btn ${selectedSector === 'ALL' ? 'active' : ''}`}
              onClick={() => setSelectedSector('ALL')}
            >
              全部 (100)
            </button>
            {sectors.map((s) => (
              <button
                key={s.sector}
                type="button"
                className={`pill-btn ${selectedSector === s.sector ? 'active' : ''}`}
                onClick={() => setSelectedSector(s.sector)}
              >
                {s.sector} {s.name} ({s.count})
              </button>
            ))}
          </div>
        </div>

        <div className="table-scroll">
          <table className="stock-table">
            <thead>
              <tr>
                <th>名称 / 赛道</th>
                <th>收盘价</th>
                <th>涨跌幅</th>
                <th>点数贡献</th>
                <th>权重%</th>
                <th>纯度</th>
                <th>PE / 股息</th>
              </tr>
            </thead>
            <tbody>
              {displayed.map((item) => (
                <tr key={item.code}>
                  <td>
                    <div className="stock-name-cell">
                      <span className="stock-name">
                        {item.name}{' '}
                        {item.limit_pct >= 20 && <span className="board-tag">±20%</span>}
                      </span>
                      <span className="stock-sub num">
                        {item.code} · {item.sector} {item.sub_segment}
                      </span>
                    </div>
                  </td>
                  <td className="num" style={{ fontWeight: 600 }}>
                    {fmtNum(item.price, 2)}
                  </td>
                  <td className={`num ${dirClass(item.change_pct)}`} style={{ fontWeight: 700 }}>
                    {fmtSigned(item.change_pct, 2, '%')}
                  </td>
                  <td className={`num ${dirClass(item.point_contribution)}`} style={{ fontWeight: 600 }}>
                    {fmtSigned(item.point_contribution, 2)}
                  </td>
                  <td className="num">
                    {fmtNum(item.current_weight, 2)}%
                  </td>
                  <td className="num" style={{ color: 'var(--text-secondary)' }}>
                    {item.purity}%
                  </td>
                  <td className="num" style={{ color: 'var(--text-secondary)', fontSize: 11 }}>
                    {fmtNum(item.pe_ttm, 1)}x / {fmtNum(item.dividend_yield, 2)}%
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
