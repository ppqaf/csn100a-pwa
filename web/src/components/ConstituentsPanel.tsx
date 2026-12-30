import { useMemo, useState } from 'react';
import { ArrowDown, BarChart3, ChevronRight, Search, ShieldCheck, X } from 'lucide-react';
import type {
  BondYields,
  ConstituentItem,
  OwnershipOverview,
  OwnershipType,
  SafetyLevel,
  SafetyOverview,
  SectorAttribution,
} from '../types';
import { dirClass, fmtNum, fmtSigned } from '../utils/format';

interface ConstituentsPanelProps {
  sectors: SectorAttribution[];
  items: ConstituentItem[];
  selectedSector: string;
  onSelectSector: (sector: string) => void;
  onInspectStock: (item: ConstituentItem) => void;
  bondYields?: BondYields;
  safetyOverview?: SafetyOverview;
  ownershipOverview?: OwnershipOverview;
  compact?: boolean;
  onOpenFull?: (sector?: string) => void;
}

type SortKey =
  | 'point_contribution'
  | 'current_weight'
  | 'change_pct'
  | 'price'
  | 'safety_score'
  | 'spread_30y'
  | 'payout_ratio';
type SortDir = 'desc' | 'asc';
type SafetyFilter = 'ALL' | SafetyLevel | 'CRITICAL_ANOMALY';
type OwnershipFilter = 'ALL' | OwnershipType;

function OwnershipBadge({
  type,
  label,
  controller,
}: {
  type?: OwnershipType;
  label?: string;
  controller?: string;
}) {
  if (!type || !label) return null;
  return (
    <span
      className={`own-badge is-${type}`}
      title={controller ? `实际控制人：${controller}` : undefined}
    >
      {label}
    </span>
  );
}

function BelowNavBadge({ pb, active }: { pb?: number | null; active?: boolean }) {
  if (!active) return null;
  return (
    <span
      className="pb-badge"
      title={
        pb !== undefined && pb !== null
          ? `破净 · 市净率 PB ${pb.toFixed(2)}x（低于1倍每股净资产）`
          : '破净 · 市净率 PB 低于1倍'
      }
    >
      破净
    </span>
  );
}

function SafetyBadge({ item }: { item: ConstituentItem }) {
  const level = item.safety_level;
  const score = item.safety_score;
  if (!level || score === undefined) return null;
  const critCount = item.critical_anomaly_count ?? 0;
  return (
    <>
      {level === 'safe' ? (
        <span className="safety-pill is-safe num">安全 {score}</span>
      ) : level === 'danger' ? (
        <span className="safety-pill is-danger num">红灯 0</span>
      ) : (
        <span className="safety-pill is-warn num">留意 {score}</span>
      )}
      {critCount > 0 && (
        <span
          className="anomaly-dot-pill num"
          title={`含 ${critCount} 项高危财务异常，点开查看详情`}
        >
          异{critCount}
        </span>
      )}
    </>
  );
}

export function ConstituentsPanel({
  sectors,
  items,
  selectedSector,
  onSelectSector,
  onInspectStock,
  bondYields,
  safetyOverview,
  ownershipOverview,
  compact = false,
  onOpenFull,
}: ConstituentsPanelProps) {
  const [query, setQuery] = useState('');
  const [safetyFilter, setSafetyFilter] = useState<SafetyFilter>('ALL');
  const [ownershipFilter, setOwnershipFilter] = useState<OwnershipFilter>('ALL');
  const [belowNavOnly, setBelowNavOnly] = useState<boolean>(false);
  const [sortBy, setSortBy] = useState<SortKey>('point_contribution');
  const [sortDir, setSortDir] = useState<SortDir>('desc');

  const belowNavCount = useMemo(
    () => safetyOverview?.below_net_asset ?? items.filter((it) => it.is_below_net_asset).length,
    [safetyOverview, items]
  );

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
      if (!compact && ownershipFilter !== 'ALL' && item.ownership_type !== ownershipFilter) return false;
      if (!compact && belowNavOnly && !item.is_below_net_asset) return false;
      if (!compact && safetyFilter !== 'ALL') {
        if (safetyFilter === 'CRITICAL_ANOMALY') {
          if ((item.critical_anomaly_count ?? 0) <= 0) return false;
        } else if (item.safety_level !== safetyFilter) {
          return false;
        }
      }
      if (!compact && q) {
        return (
          item.code.includes(q) ||
          item.name.toLowerCase().includes(q) ||
          item.sub_segment.toLowerCase().includes(q) ||
          item.csi_l2.toLowerCase().includes(q) ||
          (item.ownership_label ?? '').toLowerCase().includes(q) ||
          (item.actual_controller ?? '').toLowerCase().includes(q) ||
          (item.is_below_net_asset && ('破净'.includes(q) || q === 'pb'))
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
      const av = a[sortBy] ?? -999;
      const bv = b[sortBy] ?? -999;
      return (bv - av) * mult;
    });
  }, [items, selectedSector, ownershipFilter, belowNavOnly, safetyFilter, query, sortBy, sortDir, compact]);

  const displayed = compact ? filtered.slice(0, 6) : filtered;
  const hasFilter =
    selectedSector !== 'ALL' ||
    ownershipFilter !== 'ALL' ||
    belowNavOnly ||
    safetyFilter !== 'ALL' ||
    query.trim().length > 0;

  const renderSortIcon = (key: SortKey) => {
    if (sortBy !== key) return null;
    return (
      <ArrowDown
        size={11}
        className={`sort-arrow ${sortDir === 'asc' ? 'is-asc' : ''}`}
      />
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
              className="pill-btn active chip-enter"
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
            const scale = Math.max(Math.abs(sec.point_contribution) / maxAbsContrib, 0.03);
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
                      transform: `scaleX(${Math.min(1, scale)})`,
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

      {/* Constituents Table: Click any stock to open instant Safety Audit Drawer */}
      <section className="panel" id="constituents-table-panel">
        <div className="panel-header">
          <h2 className="panel-title">
            <ShieldCheck size={15} color="var(--ok)" />
            {compact ? '今日核心影响成分股（前6）' : `成分股排雷与明细（${filtered.length} / 100只）`}
          </h2>
          {compact && onOpenFull ? (
            <button type="button" className="pill-btn active" onClick={() => onOpenFull('ALL')}>
              全部100只 <ChevronRight size={13} />
            </button>
          ) : (
            bondYields && (
              <span className="date-chip num" title={`基准日期 ${bondYields.date}`}>
                30Y中债 {fmtNum(bondYields.cn30y, 2)}%
              </span>
            )
          )}
        </div>

        <div className="panel-sub-note">
          点击任意成分股，秒看「安不安全（六要素+红灯）」、「10项异常提醒」、股息利差与供需商业逻辑。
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
                <button
                  type="button"
                  className={`search-clear-btn ${query ? 'is-shown' : ''}`}
                  onClick={() => setQuery('')}
                  aria-label="清空搜索"
                  aria-hidden={!query}
                  tabIndex={query ? 0 : -1}
                >
                  <X size={13} />
                </button>
              </div>
            </div>

            {/* Safety Quick-Filter Chips (only show 红灯 / 高危异常 chips when count > 0) */}
            {safetyOverview && (
              <div className="chip-scroll" id="safety-filter-bar">
                <button
                  type="button"
                  id="safety-filter-all"
                  className={`pill-btn ${safetyFilter === 'ALL' ? 'active' : ''}`}
                  onClick={() => setSafetyFilter('ALL')}
                >
                  全部体检 ({items.length})
                </button>
                <button
                  type="button"
                  id="safety-filter-safe"
                  className={`pill-btn ${safetyFilter === 'safe' ? 'active-ok' : ''}`}
                  onClick={() => setSafetyFilter((f) => (f === 'safe' ? 'ALL' : 'safe'))}
                >
                  安全过关 ({safetyOverview.safe})
                </button>
                <button
                  type="button"
                  id="safety-filter-warning"
                  className={`pill-btn ${safetyFilter === 'warning' ? 'active-gold' : ''}`}
                  onClick={() => setSafetyFilter((f) => (f === 'warning' ? 'ALL' : 'warning'))}
                >
                  需留意 ({safetyOverview.warning})
                </button>
                {safetyOverview.danger > 0 && (
                  <button
                    type="button"
                    id="safety-filter-danger"
                    className={`pill-btn ${safetyFilter === 'danger' ? 'is-danger-confirm' : ''}`}
                    onClick={() => setSafetyFilter((f) => (f === 'danger' ? 'ALL' : 'danger'))}
                  >
                    触发红灯 ({safetyOverview.danger})
                  </button>
                )}
                {(safetyOverview.critical_anomaly ?? 0) > 0 && (
                  <button
                    type="button"
                    id="safety-filter-anomaly"
                    className={`pill-btn ${safetyFilter === 'CRITICAL_ANOMALY' ? 'is-danger-confirm' : ''}`}
                    onClick={() =>
                      setSafetyFilter((f) => (f === 'CRITICAL_ANOMALY' ? 'ALL' : 'CRITICAL_ANOMALY'))
                    }
                  >
                    高危异常 ({safetyOverview.critical_anomaly})
                  </button>
                )}
              </div>
            )}

            {/* Valuation & Enterprise Ownership Quick-Filter Chips (破净 | 央企 / 国企 / 民企 / 无实控) */}
            {ownershipOverview && (
              <div className="chip-scroll" id="ownership-filter-bar">
                {belowNavCount > 0 && (
                  <>
                    <button
                      type="button"
                      id="filter-below-nav"
                      className={`pill-btn ${belowNavOnly ? 'active-indigo' : ''}`}
                      onClick={() => setBelowNavOnly((v) => !v)}
                      title="仅看市净率 PB 低于 1 倍的破净成分股（可与央企/国企/民企组合筛选）"
                    >
                      破净 ({belowNavCount})
                    </button>
                    <span className="chip-sep" aria-hidden="true" />
                  </>
                )}
                <button
                  type="button"
                  id="ownership-filter-all"
                  className={`pill-btn ${ownershipFilter === 'ALL' ? 'active' : ''}`}
                  onClick={() => setOwnershipFilter('ALL')}
                >
                  全部属性
                </button>
                {ownershipOverview.central_soe > 0 && (
                  <button
                    type="button"
                    id="ownership-filter-central_soe"
                    className={`pill-btn ${ownershipFilter === 'central_soe' ? 'active-gold' : ''}`}
                    onClick={() =>
                      setOwnershipFilter((f) => (f === 'central_soe' ? 'ALL' : 'central_soe'))
                    }
                  >
                    央企 ({ownershipOverview.central_soe})
                  </button>
                )}
                {ownershipOverview.local_soe > 0 && (
                  <button
                    type="button"
                    id="ownership-filter-local_soe"
                    className={`pill-btn ${ownershipFilter === 'local_soe' ? 'active' : ''}`}
                    onClick={() =>
                      setOwnershipFilter((f) => (f === 'local_soe' ? 'ALL' : 'local_soe'))
                    }
                  >
                    国企 ({ownershipOverview.local_soe})
                  </button>
                )}
                {ownershipOverview.private > 0 && (
                  <button
                    type="button"
                    id="ownership-filter-private"
                    className={`pill-btn ${ownershipFilter === 'private' ? 'active-teal' : ''}`}
                    onClick={() =>
                      setOwnershipFilter((f) => (f === 'private' ? 'ALL' : 'private'))
                    }
                  >
                    民企 ({ownershipOverview.private})
                  </button>
                )}
                {ownershipOverview.public > 0 && (
                  <button
                    type="button"
                    id="ownership-filter-public"
                    className={`pill-btn ${ownershipFilter === 'public' ? 'active' : ''}`}
                    onClick={() =>
                      setOwnershipFilter((f) => (f === 'public' ? 'ALL' : 'public'))
                    }
                  >
                    无实控 ({ownershipOverview.public})
                  </button>
                )}
              </div>
            )}

            <div className="chip-scroll">
              <button
                type="button"
                className={`pill-btn ${selectedSector === 'ALL' ? 'active' : ''}`}
                onClick={() => onSelectSector('ALL')}
              >
                全赛道 (100)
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
                  setSafetyFilter('ALL');
                  setOwnershipFilter('ALL');
                  setBelowNavOnly(false);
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
                  <th>名称 / 安全体检</th>
                  <th>
                    <button
                      type="button"
                      className={`th-sort ${sortBy === 'price' ? 'active' : ''}`}
                      onClick={() => handleSortHeader('price')}
                    >
                      收盘价{renderSortIcon('price')}
                    </button>
                  </th>
                  <th>
                    <button
                      type="button"
                      className={`th-sort ${sortBy === 'change_pct' ? 'active' : ''}`}
                      onClick={() => handleSortHeader('change_pct')}
                    >
                      涨跌幅{renderSortIcon('change_pct')}
                    </button>
                  </th>
                  <th>
                    <button
                      type="button"
                      className={`th-sort ${sortBy === 'point_contribution' ? 'active' : ''}`}
                      onClick={() => handleSortHeader('point_contribution')}
                    >
                      点数贡献{renderSortIcon('point_contribution')}
                    </button>
                  </th>
                  {!compact && (
                    <>
                      <th>
                        <button
                          type="button"
                          className={`th-sort ${sortBy === 'safety_score' ? 'active' : ''}`}
                          onClick={() => handleSortHeader('safety_score')}
                        >
                          安全分{renderSortIcon('safety_score')}
                        </button>
                      </th>
                      <th>
                        <button
                          type="button"
                          className={`th-sort ${sortBy === 'spread_30y' ? 'active' : ''}`}
                          onClick={() => handleSortHeader('spread_30y')}
                        >
                          股息 / 30Y利差{renderSortIcon('spread_30y')}
                        </button>
                      </th>
                      <th>
                        <button
                          type="button"
                          className={`th-sort ${sortBy === 'payout_ratio' ? 'active' : ''}`}
                          onClick={() => handleSortHeader('payout_ratio')}
                        >
                          分红率{renderSortIcon('payout_ratio')}
                        </button>
                      </th>
                      <th>
                        <button
                          type="button"
                          className={`th-sort ${sortBy === 'current_weight' ? 'active' : ''}`}
                          onClick={() => handleSortHeader('current_weight')}
                        >
                          权重%{renderSortIcon('current_weight')}
                        </button>
                      </th>
                    </>
                  )}
                  <th style={{ width: 22 }} aria-label="详情" />
                </tr>
              </thead>
              <tbody>
                {displayed.map((item) => (
                  <tr
                    key={item.code}
                    className="clickable-row"
                    data-stock-code={item.code}
                    onClick={() => onInspectStock(item)}
                  >
                    <td>
                      <div className="stock-name-cell">
                        <span className="stock-name-inline">
                          <span className="stock-name">{item.name}</span>
                          <SafetyBadge item={item} />
                        </span>
                        <span className="stock-sub num">
                          <OwnershipBadge
                            type={item.ownership_type}
                            label={item.ownership_label}
                            controller={item.actual_controller}
                          />
                          <BelowNavBadge pb={item.pb_ratio} active={item.is_below_net_asset} />
                          <span>
                            {item.code} · {item.sector} {item.sub_segment}
                          </span>
                        </span>
                      </div>
                    </td>
                    <td className="num" style={{ fontWeight: 600 }}>
                      {fmtNum(item.price, 2)}
                    </td>
                    <td className={`num ${dirClass(item.change_pct)}`} style={{ fontWeight: 700 }}>
                      {fmtSigned(item.change_pct, 2, '%')}
                    </td>
                    <td
                      className={`num ${dirClass(item.point_contribution)}`}
                      style={{ fontWeight: 600 }}
                    >
                      {fmtSigned(item.point_contribution, 2)}
                    </td>
                    {!compact && (
                      <>
                        <td className="num" style={{ fontWeight: 700 }}>
                          {item.safety_score !== undefined ? `${item.safety_score}` : '--'}
                        </td>
                        <td className="num">
                          <span>{fmtNum(item.dividend_yield, 2)}%</span>
                          {item.spread_30y !== undefined && item.spread_30y !== null && (
                            <span
                              className={item.spread_30y > 0 ? 'is-up' : 'is-down'}
                              style={{ marginLeft: 4, fontSize: 11 }}
                            >
                              ({fmtSigned(item.spread_30y, 2, '%')})
                            </span>
                          )}
                        </td>
                        <td className="num" style={{ color: 'var(--text-secondary)' }}>
                          {item.payout_ratio !== undefined && item.payout_ratio !== null
                            ? `${fmtNum(item.payout_ratio, 0)}%`
                            : '--'}
                        </td>
                        <td className="num">{fmtNum(item.current_weight, 2)}%</td>
                      </>
                    )}
                    <td style={{ paddingLeft: 2, paddingRight: 8, color: 'var(--text-muted)' }}>
                      <ChevronRight size={14} />
                    </td>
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
