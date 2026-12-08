// Export card save location, the clip page's pending question, the vlog timeline's shots and captions for a video
// with no speech (dogfood 2026-12-08 fixes).

export const exportEditorEn = {
  'xe.saveTo': 'Save to',
  'xe.saveProject': 'the project folder',
  'xe.change': 'Change…',
  'xe.projectFolder': 'Use the project folder',
  'xe.copyFailed': 'Could not save into {dir} ({why}). Choose the folder again.',
  'xe.asMade': 'Ready: no change since it was made',
  'xe.question': 'Needs your answer',
  'xe.open': 'Answer',
  'xe.shot': 'Shot {n}',
  'xe.noSpeech': 'No one speaks in this video, so it has no captions. Put text on it instead:',
  'xe.addTitle': 'Add a title',
  'xe.addStamp': 'Add a text stamp',
  'xe.stampText': 'Text',
};

export const exportEditorZh: Record<keyof typeof exportEditorEn, string> = {
  'xe.saveTo': '保存到',
  'xe.saveProject': '项目文件夹',
  'xe.change': '更换…',
  'xe.projectFolder': '改回项目文件夹',
  'xe.copyFailed': '无法保存到 {dir}（{why}），请重新选择文件夹。',
  'xe.asMade': '已就绪：做好后没有改动',
  'xe.question': '需要你回答',
  'xe.open': '去回答',
  'xe.shot': '镜头 {n}',
  'xe.noSpeech': '这条视频里没有人说话，所以没有字幕。可以加文字：',
  'xe.addTitle': '加标题',
  'xe.addStamp': '加文字贴纸',
  'xe.stampText': '文字',
};

export const exportEditorFr: Record<keyof typeof exportEditorEn, string> = {
  'xe.saveTo': 'Enregistrer dans',
  'xe.saveProject': 'le dossier du projet',
  'xe.change': 'Changer…',
  'xe.projectFolder': 'Revenir au dossier du projet',
  'xe.copyFailed': 'Impossible d’enregistrer dans {dir} ({why}). Choisissez de nouveau le dossier.',
  'xe.asMade': 'Prête : aucun changement depuis sa création',
  'xe.question': 'Attend votre réponse',
  'xe.open': 'Répondre',
  'xe.shot': 'Plan {n}',
  'xe.noSpeech': 'Personne ne parle dans cette vidéo, elle n’a donc pas de sous-titres. Ajoutez du texte :',
  'xe.addTitle': 'Ajouter un titre',
  'xe.addStamp': 'Ajouter un texte',
  'xe.stampText': 'Texte',
};
