import { useMemo, useState } from 'react';
import { ArrowDown, ArrowUp, BarChart3, ChevronRight, Search, X } from 'lucide-react';
import type { ConstituentItem, SectorAttribution } from '../types';
import { dirClass, fmtNum, fmtSigned } from '../utils/format';

interface ConstituentsPanelProps {
  sectors: SectorAttribution[];
  items: ConstituentItem[];
  selectedSector: string;
  onSelectSector: (sector: string) => void;
  compact?: boolean;
  onOpenFull?: (sector?: string) => void;
}

type SortKey = 'point_contribution' | 'current_weight' | 'change_pct' | 'price' | 'purity' | 'dividend_yield';
type SortDir = 'desc' | 'asc';

export function ConstituentsPanel({
  sectors,
  items,
  selectedSector,
  onSelectSector,
  compact = false,
  onOpenFull,
}: ConstituentsPanelProps) {
  const [query, setQuery] = useState('');
  const [sortBy, setSortBy] = useState<SortKey>('point_contribution');
  const [sortDir, setSortDir] = useState<SortDir>('desc');

  const maxAbsContrib = useMemo(
    () => Math.max(...sectors.map((s) => Math.abs(s.point_contribution)), 0.1),
    [sectors]
  );

  const handleSortHeader = (key: SortKey) => {
    if (sortBy === key) {
      setSortDir((d) => (d === 'desc' ? 'asc' : 'desc'));
    } else {
      setSortBy(key);
      setSortDir('desc');
    }
  };

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = items.filter((item) => {
      if (!compact && selectedSector !== 'ALL' && item.sector !== selectedSector) return false;
      if (!compact && q) {
        return (
          item.code.includes(q) ||
          item.name.toLowerCase().includes(q) ||
          item.sub_segment.toLowerCase().includes(q) ||
          item.csi_l2.toLowerCase().includes(q)
        );
      }
      return true;
    });

    const mult = sortDir === 'desc' ? 1 : -1;
    return [...list].sort((a, b) => {
      if (sortBy === 'point_contribution') {
        const diff = Math.abs(b.point_contribution) - Math.abs(a.point_contribution);
        return diff * mult;
      }
      return (b[sortBy] - a[sortBy]) * mult;
    });
  }, [items, selectedSector, query, sortBy, sortDir, compact]);

  const displayed = compact ? filtered.slice(0, 6) : filtered;
  const hasFilter = selectedSector !== 'ALL' || query.trim().length > 0;

  const renderSortIcon = (key: SortKey) => {
    if (sortBy !== key) return null;
    return sortDir === 'desc' ? (
      <ArrowDown size={11} style={{ verticalAlign: '-1px', marginLeft: 2 }} />
    ) : (
      <ArrowUp size={11} style={{ verticalAlign: '-1px', marginLeft: 2 }} />
    );
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {/* Seven Sector Contribution Card */}
      <section className="panel" id="sector-contribution-panel">
        <div className="panel-header">
          <h2 className="panel-title">
            <BarChart3 size={15} color="var(--accent)" />
            七大赛道点数贡献
          </h2>
          {compact ? (
            <span className="sub-hint">点赛道看明细</span>
          ) : selectedSector !== 'ALL' ? (
            <button
              type="button"
              className="pill-btn active"
              onClick={() => onSelectSector('ALL')}
            >
              显示全部 ({selectedSector} ✕)
            </button>
          ) : (
            <span className="sub-hint">点击赛道可筛选下方个股</span>
          )}
        </div>

        <div className="sector-list">
          {sectors.map((sec) => {
            const widthPct = Math.max((Math.abs(sec.point_contribution) / maxAbsContrib) * 100, 3);
            const isUp = sec.point_contribution >= 0;
            const isSelected = !compact && selectedSector === sec.sector;
            return (
              <div
                key={sec.sector}
                className={`sector-row ${isSelected ? 'selected' : ''}`}
                onClick={() => {
                  if (compact && onOpenFull) {
                    onOpenFull(sec.sector);
                  } else {
                    onSelectSector(isSelected ? 'ALL' : sec.sector);
                  }
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    if (compact && onOpenFull) {
                      onOpenFull(sec.sector);
                    } else {
                      onSelectSector(isSelected ? 'ALL' : sec.sector);
                    }
                  }
                }}
              >
                <div className="sector-label">
                  <span className="sector-dot" style={{ backgroundColor: sec.color }} />
                  <span>
                    {sec.sector} {sec.name}
                  </span>
                </div>
                <div
                  className="sector-bar-track"
                  title={`目标权重 ${sec.target_weight}% · 实际 ${sec.current_weight}%`}
                >
                  <div
                    className="sector-bar-fill"
                    style={{
                      width: `${widthPct}%`,
                      backgroundColor: isUp ? 'var(--up)' : 'var(--down)',
                    }}
                  />
                </div>
                <span
                  className={`num ${dirClass(sec.point_contribution)}`}
                  style={{ textAlign: 'right', fontWeight: 700 }}
                >
                  {fmtSigned(sec.point_contribution, 2)}点
                </span>
                <span
                  className="num"
                  style={{ textAlign: 'right', color: 'var(--text-secondary)', fontSize: 11 }}
                >
                  {fmtNum(sec.current_weight, 1)}%
                </span>
              </div>
            );
          })}
        </div>
      </section>

      {/* Constituents Table: Clean Top-6 Spotlight on Home; Full Filterable & Sortable Table on Constituents Tab */}
      <section className="panel" id="constituents-table-panel">
        <div className="panel-header">
          <h2 className="panel-title">
            {compact ? '今日核心影响成分股（前6）' : `成分股明细（${filtered.length} / 100只）`}
          </h2>
          {compact && onOpenFull ? (
            <button type="button" className="pill-btn active" onClick={() => onOpenFull('ALL')}>
              全部100只 <ChevronRight size={13} />
            </button>
          ) : (
            <span className="sub-hint">点表头可排序</span>
          )}
        </div>

        {!compact && (
          <div className="filter-toolbar">
            <div className="filter-top">
              <div className="search-wrap">
                <Search size={13} className="search-icon" />
                <input
                  id="input-constituent-search"
                  type="text"
                  inputMode="search"
                  className="search-input"
                  placeholder="搜代码 / 名称 / 细分环节..."
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
                {query && (
                  <button
                    type="button"
                    className="search-clear-btn"
                    onClick={() => setQuery('')}
                    aria-label="清空搜索"
                  >
                    <X size={13} />
                  </button>
                )}
              </div>
            </div>

            <div className="chip-scroll">
              <button
                type="button"
                className={`pill-btn ${selectedSector === 'ALL' ? 'active' : ''}`}
                onClick={() => onSelectSector('ALL')}
              >
                全部 (100)
              </button>
              {sectors.map((s) => {
                const active = selectedSector === s.sector;
                return (
                  <button
                    key={s.sector}
                    type="button"
                    className={`pill-btn ${active ? 'active' : ''}`}
                    onClick={() => onSelectSector(active ? 'ALL' : s.sector)}
                  >
                    {s.sector} {s.name} ({s.count})
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {displayed.length === 0 ? (
          <div className="empty-state">
            <span>没有找到符合条件的成分股</span>
            {hasFilter && (
              <button
                type="button"
                className="pill-btn active"
                onClick={() => {
                  setQuery('');
                  onSelectSector('ALL');
                }}
              >
                重置筛选
              </button>
            )}
          </div>
        ) : (
          <div className="table-scroll">
            <table className="stock-table">
              <thead>
                <tr>
                  <th>名称 / 赛道</th>
                  <th>
                    <button type="button" className={`th-sort ${sortBy === 'price' ? 'active' : ''}`} onClick={() => handleSortHeader('price')}>
                      收盘价{renderSortIcon('price')}
                    </button>
                  </th>
                  <th>
                    <button type="button" className={`th-sort ${sortBy === 'change_pct' ? 'active' : ''}`} onClick={() => handleSortHeader('change_pct')}>
                      涨跌幅{renderSortIcon('change_pct')}
                    </button>
                  </th>
                  <th>
                    <button type="button" className={`th-sort ${sortBy === 'point_contribution' ? 'active' : ''}`} onClick={() => handleSortHeader('point_contribution')}>
                      点数贡献{renderSortIcon('point_contribution')}
                    </button>
                  </th>
                  <th>
                    <button type="button" className={`th-sort ${sortBy === 'current_weight' ? 'active' : ''}`} onClick={() => handleSortHeader('current_weight')}>
                      权重%{renderSortIcon('current_weight')}
                    </button>
                  </th>
                  {!compact && (
                    <>
                      <th>
                        <button type="button" className={`th-sort ${sortBy === 'purity' ? 'active' : ''}`} onClick={() => handleSortHeader('purity')}>
                          纯度{renderSortIcon('purity')}
                        </button>
                      </th>
                      <th>
                        <button type="button" className={`th-sort ${sortBy === 'dividend_yield' ? 'active' : ''}`} onClick={() => handleSortHeader('dividend_yield')}>
                          PE / 股息{renderSortIcon('dividend_yield')}
                        </button>
                      </th>
                    </>
                  )}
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
                    <td className="num">{fmtNum(item.current_weight, 2)}%</td>
                    {!compact && (
                      <>
                        <td className="num" style={{ color: 'var(--text-secondary)' }}>
                          {item.purity}%
                        </td>
                        <td className="num" style={{ color: 'var(--text-secondary)', fontSize: 11 }}>
                          {fmtNum(item.pe_ttm, 1)}x / {fmtNum(item.dividend_yield, 2)}%
                        </td>
                      </>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
