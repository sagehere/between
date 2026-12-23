<script setup lang="ts">
const uid = "dusk" + Math.random().toString(36).slice(2, 8);

const stars = [
  [70, 46, 1.5], [152, 92, 1], [235, 36, 1.2], [318, 118, 1], [392, 58, 1.5], [470, 142, 1],
  [535, 44, 1.2], [610, 98, 1], [678, 38, 1.4], [752, 128, 1], [826, 62, 1.5], [862, 154, 1],
  [118, 154, 1], [284, 172, 1], [430, 22, 1], [566, 168, 1], [716, 178, 1], [34, 114, 1.2],
  [480, 104, 1], [196, 22, 1], [648, 154, 1], [806, 184, 0.9],
];
</script>

<template>
  <svg
    class="dusk-scape"
    viewBox="0 0 900 520"
    preserveAspectRatio="xMidYMax slice"
    role="img"
    aria-label="暮色中的远山、月光与湖面"
  >
    <defs>
      <linearGradient :id="`${uid}-sky`" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#0c0d26" />
        <stop offset="42%" stop-color="#231d4e" />
        <stop offset="70%" stop-color="#4e3465" />
        <stop offset="100%" stop-color="#9b6477" />
      </linearGradient>
      <radialGradient :id="`${uid}-moon`" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stop-color="#fff4cf" stop-opacity="0.95" />
        <stop offset="35%" stop-color="#ffe1a3" stop-opacity="0.42" />
        <stop offset="100%" stop-color="#ffe1a3" stop-opacity="0" />
      </radialGradient>
      <linearGradient :id="`${uid}-far`" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#3a3268" />
        <stop offset="100%" stop-color="#25214d" />
      </linearGradient>
      <linearGradient :id="`${uid}-mid`" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#221f49" />
        <stop offset="100%" stop-color="#151534" />
      </linearGradient>
      <linearGradient :id="`${uid}-lake`" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#4a3a76" />
        <stop offset="22%" stop-color="#2b2756" />
        <stop offset="65%" stop-color="#151536" />
        <stop offset="100%" stop-color="#090b20" />
      </linearGradient>
      <linearGradient :id="`${uid}-glow`" x1="0" y1="0" x2="1" y2="0">
        <stop offset="0%" stop-color="#ffd991" stop-opacity="0" />
        <stop offset="50%" stop-color="#ffd991" stop-opacity="0.55" />
        <stop offset="100%" stop-color="#ffd991" stop-opacity="0" />
      </linearGradient>
      <filter :id="`${uid}-blur`" x="-30%" y="-30%" width="160%" height="160%">
        <feGaussianBlur stdDeviation="8" />
      </filter>
    </defs>

    <rect width="900" height="520" :fill="`url(#${uid}-sky)`" />
    <ellipse cx="640" cy="295" rx="360" ry="90" fill="#f1a679" opacity="0.12" :filter="`url(#${uid}-blur)`" />

    <g class="star-layer">
      <circle
        v-for="(s, i) in stars"
        :key="i"
        :cx="s[0]"
        :cy="s[1]"
        :r="s[2]"
        fill="#fff7e4"
        class="star"
        :style="{ animationDelay: `${(i % 7) * 0.45}s`, opacity: 0.25 + (i % 4) * 0.16 }"
      />
    </g>

    <circle cx="650" cy="124" r="132" :fill="`url(#${uid}-moon)`" class="moon-halo" />
    <circle cx="650" cy="124" r="58" fill="#fff0c8" opacity="0.96" />
    <circle cx="650" cy="124" r="58" fill="#f5d394" opacity="0.35" class="moon-core" />
    <circle cx="674" cy="108" r="12" fill="#e8c07c" opacity="0.28" />
    <circle cx="632" cy="142" r="8" fill="#e8c07c" opacity="0.22" />

    <g opacity="0.22" fill="#d9c9ff">
      <ellipse cx="300" cy="140" rx="190" ry="17" :filter="`url(#${uid}-blur)`" />
      <ellipse cx="520" cy="190" rx="230" ry="20" :filter="`url(#${uid}-blur)`" />
      <ellipse cx="760" cy="122" rx="140" ry="12" :filter="`url(#${uid}-blur)`" />
    </g>

    <!-- far mountains -->
    <path
      d="M0 310 L62 288 L120 300 L185 252 L244 286 L310 236 L376 280 L450 244 L520 286 L590 252 L656 276 L728 232 L800 272 L860 250 L900 262 L900 360 L0 360 Z"
      :fill="`url(#${uid}-far)`"
      opacity="0.88"
    />
    <path
      d="M0 332 L70 306 L140 326 L218 290 L286 322 L360 288 L430 318 L505 292 L590 326 L660 300 L744 328 L820 300 L900 320 L900 370 L0 370 Z"
      :fill="`url(#${uid}-mid)`"
    />
    <path
      d="M0 350 L100 330 L190 346 L290 320 L380 344 L470 326 L570 350 L670 330 L760 346 L840 328 L900 344 L900 374 L0 374 Z"
      fill="#0d0e25"
      opacity="0.88"
    />

    <!-- lake -->
    <rect x="0" y="354" width="900" height="166" :fill="`url(#${uid}-lake)`" />
    <ellipse cx="650" cy="372" rx="120" ry="30" :fill="`url(#${uid}-glow)`" opacity="0.8" />
    <g fill="#ffdd9e">
      <ellipse cx="650" cy="378" rx="62" ry="3" opacity="0.55" />
      <ellipse cx="644" cy="390" rx="46" ry="2.6" opacity="0.42" />
      <ellipse cx="658" cy="404" rx="34" ry="2.2" opacity="0.32" />
      <ellipse cx="648" cy="420" rx="22" ry="1.8" opacity="0.24" />
      <ellipse cx="655" cy="438" rx="14" ry="1.4" opacity="0.16" />
    </g>
    <g fill="#b7a8e6" opacity="0.16">
      <path d="M0 366 L100 360 L190 368 L290 358 L380 367 L470 358 L570 368 L670 360 L760 368 L840 360 L900 366 L900 374 L0 374 Z" />
      <path d="M0 388 L140 380 L260 390 L410 378 L560 390 L700 380 L830 390 L900 384 L900 389 L0 396 Z" />
    </g>
    <g fill="none" stroke="#d6c3ff" stroke-width="1.4" stroke-linecap="round" opacity="0.28">
      <path d="M60 398 q40 -5 84 0 t84 0" />
      <path d="M250 430 q50 -6 100 0 t100 0" />
      <path d="M560 456 q42 -5 86 0 t86 0" />
      <path d="M90 470 q60 -6 120 0 t120 0" />
      <path d="M700 410 q36 -4 70 0" />
    </g>

    <!-- foreground shores and pines -->
    <path d="M0 520 L0 418 C72 424 112 452 162 474 C214 496 290 500 348 520 Z" fill="#07091b" />
    <path d="M900 520 L900 430 C844 434 800 458 752 476 C700 496 654 504 610 520 Z" fill="#07091b" />
    <g fill="#060818">
      <path d="M96 444 L118 390 L140 444 Z" />
      <path d="M104 412 L124 368 L144 412 Z" opacity="0.9" />
      <path d="M58 438 L74 406 L90 438 Z" opacity="0.75" />
      <path d="M790 448 L814 394 L838 448 Z" />
      <path d="M804 420 L822 380 L842 420 Z" opacity="0.9" />
      <path d="M846 448 L860 416 L874 448 Z" opacity="0.75" />
    </g>
  </svg>
</template>

<style scoped>
.dusk-scape {
  display: block;
  width: 100%;
  height: 100%;
}
.star {
  animation: twinkle 4.2s ease-in-out infinite;
}
.moon-halo {
  animation: breathe 7s ease-in-out infinite;
  transform-origin: 650px 124px;
}
.moon-core {
  animation: breathe 7s ease-in-out infinite;
}
@keyframes twinkle {
  0%, 100% { opacity: 0.25; }
  50% { opacity: 0.95; }
}
@keyframes breathe {
  0%, 100% { opacity: 0.85; }
  50% { opacity: 1; }
}
</style>
