// Public tag identifiers only. No account credentials or API keys belong in a static build.
const google = process.env.GOOGLE_ADS_SEND_TO?.trim() || '';
const openai = process.env.OPENAI_PIXEL_ID?.trim() || '';
if (google && !/^AW-\d+\/[A-Za-z0-9_-]+$/.test(google)) throw new Error('Expected Google Ads AW-ID/label');
if (openai && !/^[A-Za-z0-9_-]{1,128}$/.test(openai)) throw new Error('Invalid OpenAI Pixel ID');
export const measurement = { google, openai, enabled: Boolean(google || openai) };
