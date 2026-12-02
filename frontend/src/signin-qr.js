/** 签到链接与二维码生成（签到页、大屏页、支部端弹窗共用）。 */

import QRCode from "qrcode";

function base() {
  return `${window.location.origin}${window.location.pathname}`;
}

/** 签到页链接；带 k 时才可提交签到（动态签名 60 秒有效）。 */
export function signinLink(code, k = "") {
  return `${base()}#/signin/${code}${k ? `?k=${k}` : ""}`;
}

/** 大屏投影链接；页面自己轮询动态签名，长期有效。 */
export function boardLink(code) {
  return `${base()}#/signin/${code}/board`;
}

export async function makeQrDataUrl(text, width = 480) {
  return QRCode.toDataURL(text, {
    margin: 1,
    width,
    errorCorrectionLevel: "M",
    color: { dark: "#8c1d1d", light: "#ffffff" },
  });
}
