/**
 * Warm healthcare illustrations for medicine categories, batch cards, and the landing network scene.
 */

export function MedicineCategoryIllustration({
  storageRequirement,
  dosageForm = '',
  size = 44,
}: {
  storageRequirement: string;
  dosageForm?: string;
  size?: number;
}) {
  const lower = dosageForm.toLowerCase();

  if (storageRequirement === 'COLD_CHAIN' || lower.includes('vial') || lower.includes('ampoule') || lower.includes('injection')) {
    return (
      <svg width={size} height={size} viewBox="0 0 48 48" fill="none" aria-hidden="true">
        <rect x="6" y="6" width="36" height="36" rx="12" fill="#E5F2F0" />
        <rect x="18" y="15" width="12" height="21" rx="3" fill="#FFFFFF" stroke="#3D6D67" strokeWidth="2" />
        <rect x="19.5" y="11" width="9" height="4" rx="1.5" fill="#76A6A0" />
        <rect x="20" y="23" width="8" height="9" rx="1" fill="#A9CEC9" />
        <path d="M33 13 L35 17 M31 15 H37" stroke="#3D6D67" strokeWidth="1.8" strokeLinecap="round" />
      </svg>
    );
  }

  if (lower.includes('inhaler') || lower.includes('mdi')) {
    return (
      <svg width={size} height={size} viewBox="0 0 48 48" fill="none" aria-hidden="true">
        <rect x="6" y="6" width="36" height="36" rx="12" fill="#EDF3EE" />
        <path d="M19 14 H28 V28 L33 30 V35 H20 L19 29 Z" fill="#FFFFFF" stroke="#4C6B4E" strokeWidth="2" strokeLinejoin="round" />
        <rect x="21" y="10" width="5" height="4" rx="1" fill="#829C83" />
      </svg>
    );
  }

  if (lower.includes('sachet')) {
    return (
      <svg width={size} height={size} viewBox="0 0 48 48" fill="none" aria-hidden="true">
        <rect x="6" y="6" width="36" height="36" rx="12" fill="#FCF2DC" />
        <rect x="14" y="12" width="20" height="24" rx="4" fill="#FFFFFF" stroke="#784B0D" strokeWidth="2" />
        <line x1="14" y1="17" x2="34" y2="17" stroke="#E5C07B" strokeWidth="2" />
        <path d="M24 21 V29 M20 25 H28" stroke="#829C83" strokeWidth="2.2" strokeLinecap="round" />
      </svg>
    );
  }

  return (
    <svg width={size} height={size} viewBox="0 0 48 48" fill="none" aria-hidden="true">
      <rect x="6" y="6" width="36" height="36" rx="12" fill="#E7F2EA" />
      <g transform="translate(24,24) rotate(-35) translate(-9,-14)">
        <rect x="0" y="0" width="18" height="28" rx="9" fill="#FFFFFF" stroke="#4C6B4E" strokeWidth="2" />
        <path d="M0 14 H18 V19 C18 24 14 28 9 28 C4 28 0 24 0 19 Z" fill="#829C83" />
      </g>
    </svg>
  );
}

export function LandingNetworkIllustration() {
  return (
    <svg
      viewBox="0 0 540 380"
      fill="none"
      role="img"
      aria-label="Illustration of connected regional medical warehouse, district hospital, and rural clinic linked by animated medicine supply routes"
      style={{ width: '100%', height: 'auto', maxWidth: '540px' }}
    >
      {/* Warm organic backdrop */}
      <rect x="16" y="16" width="508" height="348" rx="28" fill="#FBF9F4" stroke="rgba(52,59,53,0.1)" />
      <circle cx="135" cy="110" r="78" fill="rgba(130,156,131,0.12)" />
      <circle cx="405" cy="245" r="95" fill="rgba(118,166,160,0.13)" />

      {/* Animated supply routes */}
      <path
        d="M140 165 Q255 82 365 130"
        stroke="#76A6A0"
        strokeWidth="3"
        strokeDasharray="8 6"
        className="route-flow-dash"
      />
      <path
        d="M140 185 Q245 268 380 265"
        stroke="#829C83"
        strokeWidth="3"
        strokeDasharray="8 6"
        className="route-flow-dash"
      />
      <path
        d="M390 155 Q420 205 395 245"
        stroke="#C86D51"
        strokeWidth="2.5"
        strokeDasharray="6 6"
        className="route-flow-dash"
      />

      {/* Node 1: Regional Warehouse Hub */}
      <g transform="translate(55, 118)">
        <rect x="0" y="0" width="112" height="92" rx="18" fill="#FFFFFF" stroke="rgba(52,59,53,0.14)" />
        <rect x="20" y="18" width="44" height="32" rx="6" fill="#E5F2F0" stroke="#3D6D67" strokeWidth="2" />
        <path d="M20 28 H64" stroke="#76A6A0" strokeWidth="2" />
        <rect x="74" y="20" width="20" height="28" rx="4" fill="#E7F2EA" stroke="#4C6B4E" strokeWidth="1.8" />
        <text x="16" y="72" fill="#343B35" fontSize="12" fontWeight="700" fontFamily="Plus Jakarta Sans, sans-serif">
          Regional Hub
        </text>
      </g>

      {/* Node 2: District Hospital */}
      <g transform="translate(340, 74)">
        <rect x="0" y="0" width="144" height="92" rx="18" fill="#FFFFFF" stroke="rgba(52,59,53,0.14)" />
        <rect x="18" y="16" width="36" height="36" rx="8" fill="#E7F2EA" stroke="#4C6B4E" strokeWidth="2" />
        <path d="M36 24 V44 M26 34 H46" stroke="#4C6B4E" strokeWidth="3" strokeLinecap="round" />
        <text x="64" y="34" fill="#343B35" fontSize="12" fontWeight="700" fontFamily="Plus Jakarta Sans, sans-serif">
          District
        </text>
        <text x="64" y="50" fill="#343B35" fontSize="12" fontWeight="700" fontFamily="Plus Jakarta Sans, sans-serif">
          Hospital
        </text>
        <rect x="18" y="64" width="96" height="12" rx="6" fill="#E7F2EA" />
        <rect x="18" y="64" width="68" height="12" rx="6" fill="#829C83" />
      </g>

      {/* Node 3: Rural PHC */}
      <g transform="translate(332, 224)">
        <rect x="0" y="0" width="166" height="96" rx="18" fill="#FFFFFF" stroke="rgba(223,158,153,0.75)" />
        <rect x="14" y="16" width="34" height="34" rx="9" fill="#FAE6E4" stroke="#8E2C26" strokeWidth="1.8" />
        <path d="M31 25 V41 M23 33 H39" stroke="#8E2C26" strokeWidth="2.6" strokeLinecap="round" />
        <text x="56" y="32" fill="#343B35" fontSize="12" fontWeight="700" fontFamily="Plus Jakarta Sans, sans-serif">
          Rural PHC
        </text>
        <text x="56" y="48" fill="#8E2C26" fontSize="10.5" fontWeight="600" fontFamily="Inter, sans-serif">
          Protected Transfer
        </text>
        <rect x="14" y="64" width="138" height="14" rx="7" fill="#E5F2F0" />
        <text x="26" y="75" fill="#2B5A55" fontSize="9.5" fontWeight="700" fontFamily="JetBrains Mono, monospace">
          OTP VERIFIED
        </text>
      </g>

      {/* Floating medical bottle, capsule, and stethoscope details */}
      <g transform="translate(222, 46)">
        <rect x="0" y="0" width="44" height="44" rx="12" fill="#FFFFFF" stroke="rgba(52,59,53,0.1)" />
        <rect x="16" y="14" width="12" height="18" rx="3" fill="#76A6A0" />
        <rect x="18" y="10" width="8" height="4" rx="1" fill="#343B35" />
      </g>

      <g transform="translate(188, 250)">
        <rect x="0" y="0" width="48" height="48" rx="14" fill="#FFFFFF" stroke="rgba(52,59,53,0.1)" />
        <g transform="translate(24,24) rotate(-30) translate(-7,-11)">
          <rect x="0" y="0" width="14" height="22" rx="7" fill="#E7F2EA" stroke="#4C6B4E" strokeWidth="1.8" />
          <path d="M0 11 H14 V15 C14 18.8 10.8 22 7 22 C3.2 22 0 18.8 0 15 Z" fill="#829C83" />
        </g>
      </g>
    </svg>
  );
}
