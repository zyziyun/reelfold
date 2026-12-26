export const tour = {
  en: {
    guide: 'How to review footage',
    title: 'Explore Reelfold', full: 'Watch all 30 seconds', fail: 'Preview unavailable. Try the full demo.',
    note: 'Recorded in Reelfold 0.3.1 with sample projects, simulated jobs and a mobile browser viewport.',
    tourNote: 'Footage review was recorded in the Mac app with sample clips. The other demos use sample projects, simulated jobs and a mobile browser view.',
    review: ['Review footage', 'Trim the opening of a clip. Pause on the Seine and add a note. Drag a photo onto the note to show it on the right for three seconds. Each clip stays separate.', 'Trim the opening', 'Add a timed note', 'Attach the photo', 'Review the result'],
    scenes: [
      ['Parallel projects', 'Follow two cuts at once. Switch projects to see which clips are rendering and what comes next.', 'Both jobs', 'Six clips', 'Three clips'],
      ['Review from your phone', 'Approve a cut on your phone, then play a preview. Your Mac keeps running the edit.', 'Projects', 'Approve cut', 'Play preview'],
      ['One cut, three formats', 'Choose your platforms together. Compare the framing for YouTube, TikTok and Xiaohongshu before export.', 'Landscape', 'Vertical', '3:4', 'Export'],
    ],
  },
  zh: {
    guide: '查看拉片指南',
    title: '体验千剪', full: '看完整演示 · 30 秒', fail: '预览暂时无法播放，请打开完整演示。',
    note: '使用千剪 0.3.1 录制，含示例项目、模拟并行任务和手机尺寸的浏览器。',
    tourNote: '素材拉片为 Mac 应用实录，使用示例素材。其余演示含示例项目、模拟任务和手机尺寸的浏览器。',
    review: ['素材拉片', '剪掉热气球镜头的开头。看到塞纳河畔，暂停记一句「右边放张照片，停 3 秒」。把照片拖到这条要求上，提交后接着看下一条。每条单独出片，原片保留。', '剪掉开头', '记录叠图要求', '拖入照片', '复看叠图效果'],
    scenes: [
      ['多项目并行', '两组视频同时剪。切换项目，看看哪条正在渲染、下一步要做什么。', '查看任务', '六条切片', '三条切片'],
      ['手机远程审片', '电脑继续剪，手机上确认要不要删掉口头禅，再点开成片预览。', '项目列表', '确认剪辑', '播放预览'],
      ['多平台画幅', '一次选好平台，导出前切换 YouTube 横屏、TikTok 竖屏和小红书 3:4，检查每个版本的构图。', '横屏', '竖屏', '3:4', '导出'],
    ],
  },
  fr: {
    guide: 'Guide du dérushage',
    title: 'Découvrir Reelfold', full: 'Voir les 30 secondes', fail: 'Aperçu indisponible. Essayez la démo complète.',
    note: 'Enregistré avec Reelfold 0.3.1, des exemples, des tâches simulées et un navigateur au format mobile.',
    tourNote: 'Le dérushage a été filmé dans l’application Mac avec des rushes de démonstration. Les autres séquences incluent des tâches simulées et un navigateur au format mobile.',
    review: ['Dérushage', 'Coupez le début du plan. Sur la vue de Paris, notez « Photo à droite pendant 3 secondes ». Glissez la photo sur la note et vérifiez le résultat.', 'Couper le début', 'Ajouter une note', 'Joindre la photo', 'Revoir le résultat'],
    scenes: [
      ['Projets en parallèle', 'Passez d’un montage à l’autre pour suivre le rendu des deux séries.', 'En cours', 'Six clips', 'Trois clips'],
      ['Révision sur téléphone', 'Validez une coupe et regardez un aperçu sur votre téléphone pendant que le Mac travaille.', 'Projets', 'Valider', 'Aperçu'],
      ['Un montage, trois formats', 'Choisissez vos plateformes et vérifiez le cadrage pour YouTube, TikTok et Xiaohongshu.', 'Paysage', 'Portrait', '3:4', 'Export'],
    ],
  },
  es: {
    guide: 'Guía de revisión de tomas',
    title: 'Explora Reelfold', full: 'Ver los 30 segundos', fail: 'Vista previa no disponible. Prueba la demo completa.',
    note: 'Grabado con Reelfold 0.3.1, proyectos de ejemplo, tareas simuladas y un navegador de tamaño móvil.',
    tourNote: 'La revisión de tomas se grabó en la app para Mac con material de ejemplo. Las demás demos incluyen tareas simuladas y un navegador en formato móvil.',
    review: ['Revisión de tomas', 'Recorta el inicio de la toma. Al llegar a la vista de París, anota «Foto a la derecha durante 3 segundos». Arrastra la foto a la nota y revisa el resultado.', 'Recortar el inicio', 'Anotar el cambio', 'Adjuntar la foto', 'Ver el resultado'],
    scenes: [
      ['Proyectos en paralelo', 'Cambia de proyecto para ver cómo avanza el montaje de las dos series.', 'En curso', 'Seis clips', 'Tres clips'],
      ['Revisa desde el móvil', 'Aprueba un corte y mira el resultado desde el móvil mientras el Mac sigue trabajando.', 'Proyectos', 'Aprobar', 'Reproducir'],
      ['Un vídeo, tres formatos', 'Elige las plataformas y comprueba el encuadre para YouTube, TikTok y Xiaohongshu.', 'Horizontal', 'Vertical', '3:4', 'Exportar'],
    ],
  },
};
export const scenes = [
  { id: 'review', seconds: 20, cues: [0, 5.5, 9.25, 14.75] },
  { id: 'jobs', seconds: 8, cues: [0, 1.7, 4.7] },
  { id: 'mobile', seconds: 12, cues: [0, 1.7, 8.2] },
  { id: 'formats', seconds: 10, cues: [0, 1.7, 3.6, 9] },
];

export const scenePath = (id: string) => id === 'review' ? '/media/tour-review' : '/media/tour-031-' + id;
