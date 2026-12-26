#include <jni.h>
#include <android/log.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#include <atomic>
#include <mutex>
#include <map>
#include <dlfcn.h>

#include "qwen.h"

#define LOG_TAG "tingben-native"
#define LOGI(...) __android_log_print(ANDROID_LOG_INFO,  LOG_TAG, __VA_ARGS__)
#define LOGE(...) __android_log_print(ANDROID_LOG_ERROR, LOG_TAG, __VA_ARGS__)

static std::atomic<bool> g_cancel{false};

static void throwJava(JNIEnv * env, const char * msg) {
    jclass cls = env->FindClass("java/lang/IllegalStateException");
    if (cls) env->ThrowNew(cls, msg);
}

static jclass g_eventLogCls = nullptr;
static void note(JNIEnv * env, const char * action, const char * detail) {
    if (g_eventLogCls == nullptr) {
        jclass local = env->FindClass("com/tingben/app/diag/EventLog");
        if (!local) { env->ExceptionClear(); return; }
        g_eventLogCls = (jclass) env->NewGlobalRef(local);
        env->DeleteLocalRef(local);
    }
    if (!g_eventLogCls) return;
    jmethodID m = env->GetStaticMethodID(
        g_eventLogCls, "nativeNote", "(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)V");
    if (!m) { env->ExceptionClear(); return; }
    jstring k = env->NewStringUTF("ENGINE");
    jstring a = env->NewStringUTF(action);
    jstring d = env->NewStringUTF(detail);
    env->CallStaticVoidMethod(g_eventLogCls, m, k, a, d);
    if (env->ExceptionCheck()) env->ExceptionClear();
    env->DeleteLocalRef(k); env->DeleteLocalRef(a); env->DeleteLocalRef(d);
}

static bool writeWav16(const char * path, const float * samples, int n) {
    if (n <= 0 || !samples) return false;
    const int32_t rate = 24000, ch = 1, bits = 16;
    const int32_t dataBytes = n * 2;
    FILE * f = fopen(path, "wb");
    if (!f) return false;

    unsigned char h[44] = {0};
    auto put32 = [&](int off, uint32_t v) {
        h[off] = v & 0xff; h[off+1] = (v >> 8) & 0xff;
        h[off+2] = (v >> 16) & 0xff; h[off+3] = (v >> 24) & 0xff;
    };
    auto put16 = [&](int off, uint16_t v) { h[off] = v & 0xff; h[off+1] = (v >> 8) & 0xff; };
    memcpy(h, "RIFF", 4);        put32(4, 36 + dataBytes);
    memcpy(h + 8, "WAVE", 4);    memcpy(h + 12, "fmt ", 4);
    put32(16, 16); put16(20, 1); put16(22, ch);
    put32(24, rate); put32(28, rate * ch * 2); put16(32, ch * 2); put16(34, bits);
    memcpy(h + 36, "data", 4);   put32(40, dataBytes);
    if (fwrite(h, 1, 44, f) != 44) { fclose(f); return false; }

    bool ok = true;
    const int BUF = 4096;
    int16_t buf[BUF];
    int written = 0;
    while (written < n) {
        int m = n - written < BUF ? n - written : BUF;
        for (int i = 0; i < m; ++i) {
            float v = samples[written + i];
            if (v > 1.0f) v = 1.0f; else if (v < -1.0f) v = -1.0f;
            buf[i] = (int16_t)(v * 32767.0f);
        }
        if (fwrite(buf, sizeof(int16_t), m, f) != (size_t)m) { ok = false; break; }
        written += m;
    }
    fclose(f);
    return ok;
}

extern "C" {

JNIEXPORT jstring JNICALL
Java_com_tingben_app_engine_NativeEngine_nativeVersion(JNIEnv * env, jobject) {
    char buf[256];
    snprintf(buf, sizeof(buf), "qwen-tts=%s | abi=%d", qt_version(), QT_ABI_VERSION);
    return env->NewStringUTF(buf);
}

JNIEXPORT void JNICALL
Java_com_tingben_app_engine_NativeEngine_nativeCancel(JNIEnv *, jobject) {
    g_cancel.store(true);
}

JNIEXPORT void JNICALL
Java_com_tingben_app_engine_NativeEngine_nativeCancelReset(JNIEnv *, jobject) {
    g_cancel.store(false);
}

static bool ttsCancelCb(void *) { return g_cancel.load(); }

struct VoiceRefState {
    std::vector<float> pcm;
    std::string        text;
    qt_voice_ref       latent{};
    bool               latentOk = false;
};
static std::mutex g_refMu;
static std::map<qt_context *, VoiceRefState> g_refs;

typedef int  (*QtExtractRefFn)(qt_context *, const float *, int, qt_voice_ref *);
typedef void (*QtFreeRefFn)(qt_voice_ref *);
static QtExtractRefFn extractRefFn() {
    static auto f = (QtExtractRefFn) dlsym(RTLD_DEFAULT, "qt_extract_voice_ref");
    return f;
}
static QtFreeRefFn freeRefFn() {
    static auto f = (QtFreeRefFn) dlsym(RTLD_DEFAULT, "qt_voice_ref_free");
    return f;
}
static void releaseRefLocked(VoiceRefState & st) {
    if (st.latentOk && freeRefFn()) freeRefFn()(&st.latent);
    st.latent = qt_voice_ref{};
    st.latentOk = false;
}

JNIEXPORT jlong JNICALL
Java_com_tingben_app_engine_NativeEngine_ttsLoad(
        JNIEnv * env, jobject, jstring jTalker, jstring jCodec, jstring jDevice) {
    const char * talker = env->GetStringUTFChars(jTalker, nullptr);
    const char * codec  = env->GetStringUTFChars(jCodec, nullptr);
    const char * device = jDevice ? env->GetStringUTFChars(jDevice, nullptr) : nullptr;
    LOGI("ttsLoad: talker=%s codec=%s device=%s", talker, codec, device ? device : "(auto)");

    qt_init_params p;
    qt_init_default_params(&p);
    p.talker_path = talker;
    p.codec_path  = codec;
    p.device      = (device && device[0]) ? device : nullptr;
    p.max_batch   = 1;
    p.use_fa      = false;
    p.clamp_fp16  = true;

    auto * q = qt_init(&p);
    env->ReleaseStringUTFChars(jTalker, talker);
    env->ReleaseStringUTFChars(jCodec, codec);
    if (jDevice) env->ReleaseStringUTFChars(jDevice, device);

    if (!q) {
        const char * err = qt_last_error ? qt_last_error() : "unknown";
        LOGE("qt_init failed: %s", err);
        char msg[512];
        snprintf(msg, sizeof(msg), "TTS 引擎加载失败：%s", err);
        throwJava(env, msg);
        return 0;
    }
    LOGI("ttsLoad OK handle=%p model=%s speakers=%d", (void*)q,
         qt_model_type ? qt_model_type(q) : "?", qt_n_speakers ? qt_n_speakers(q) : -1);
    return (jlong)(intptr_t)q;
}

JNIEXPORT jint JNICALL
Java_com_tingben_app_engine_NativeEngine_ttsSynthesizeRaw(
        JNIEnv * env, jobject, jlong handle, jstring jText, jstring jInstruct,
        jstring jSpeaker, jstring jLang, jstring jOutWav,
        jlong seed, jint maxNewTokens,
        jfloat temperature, jint topK, jfloat topP, jfloat repetitionPenalty,
        jfloat subTemperature, jint subTopK, jfloat subTopP) {
    auto * q = (qt_context *)(intptr_t)handle;
    if (!q) { throwJava(env, "TTS 未加载"); return -1; }
    std::unique_lock<std::mutex> refLock(g_refMu, std::defer_lock);

    const char * text     = env->GetStringUTFChars(jText, nullptr);
    const char * instruct = jInstruct ? env->GetStringUTFChars(jInstruct, nullptr) : nullptr;
    const char * speaker  = jSpeaker ? env->GetStringUTFChars(jSpeaker, nullptr) : nullptr;
    const char * lang     = jLang ? env->GetStringUTFChars(jLang, nullptr) : nullptr;
    const char * outPath  = env->GetStringUTFChars(jOutWav, nullptr);

    qt_tts_params tp;
    qt_tts_default_params(&tp);
    tp.text     = text;
    tp.lang     = (lang && lang[0]) ? lang : "auto";

    const char * mt = qt_model_type ? qt_model_type(q) : nullptr;
    const bool isBase   = mt && std::strcmp(mt, "base") == 0;
    const bool isCustom = mt && std::strcmp(mt, "custom_voice") == 0;
    if (isBase) {
        tp.instruct = nullptr;
        tp.speaker  = nullptr;
        refLock.lock();
        auto it = g_refs.find(q);
        if (it != g_refs.end()) {
            VoiceRefState & st = it->second;
            if (st.latentOk && st.latent.ref_spk_emb) {
                tp.ref_spk_emb = st.latent.ref_spk_emb;
                tp.ref_spk_dim = st.latent.ref_spk_dim;
                if (st.latent.ref_codes && st.latent.ref_T > 0 && !st.text.empty()) {
                    tp.ref_codes = st.latent.ref_codes;
                    tp.ref_T     = st.latent.ref_T;
                    tp.ref_text  = st.text.c_str();
                }
            } else if (!st.pcm.empty()) {
                tp.ref_audio_24k = st.pcm.data();
                tp.ref_n_samples = (int)st.pcm.size();
                tp.ref_text = st.text.empty() ? nullptr : st.text.c_str();
            }
        }
    } else if (isCustom) {
        tp.instruct = (instruct && instruct[0]) ? instruct : nullptr;
        tp.speaker  = (speaker && speaker[0]) ? speaker : nullptr;
    } else {
        tp.instruct = (instruct && instruct[0]) ? instruct : nullptr;
        tp.speaker  = nullptr;
    }

    tp.seed                = (int64_t)seed;
    tp.max_new_tokens      = (int)maxNewTokens;
    tp.temperature         = (float)temperature;
    tp.top_k               = (int)topK;
    tp.top_p               = (float)topP;
    tp.repetition_penalty  = (float)repetitionPenalty;
    tp.subtalker_temperature = (float)subTemperature;
    tp.subtalker_top_k       = (int)subTopK;
    tp.subtalker_top_p       = (float)subTopP;

    LOGI("TTS_PARAMS_APPLIED mode=%s seed=%lld max=%d temp=%.3f top_k=%d top_p=%.3f rep=%.3f "
         "subTemp=%.3f subTopK=%d subTopP=%.3f lang=%s speaker=%s refN=%d refMode=%s instruct=%.40s",
         mt ? mt : "?", (long long)tp.seed, tp.max_new_tokens, tp.temperature, tp.top_k, tp.top_p,
         tp.repetition_penalty, tp.subtalker_temperature, tp.subtalker_top_k,
         tp.subtalker_top_p, tp.lang ? tp.lang : "auto",
         tp.speaker ? tp.speaker : "(null)", tp.ref_n_samples,
         tp.ref_spk_emb ? "latent" : (tp.ref_audio_24k ? "raw" : "none"),
         tp.instruct ? tp.instruct : "(null)");

    tp.cancel   = ttsCancelCb;
    tp.on_chunk = nullptr;

    qt_audio audio;
    memset(&audio, 0, sizeof(audio));
    int status = qt_synthesize(q, &tp, &audio);
    if (refLock.owns_lock()) refLock.unlock();

    int ret = status;
    if (status == 0 && audio.n_samples > 0) {
        if (audio.sample_rate != 24000 || audio.channels != 1) {
            LOGE("unexpected audio format %d Hz / %d ch", audio.sample_rate, audio.channels);
            ret = -11;
        } else if (!writeWav16(outPath, audio.samples, audio.n_samples)) {
            LOGE("writeWav16 failed: %s", outPath);
            ret = -10;
        } else {
            LOGI("ttsSynthesize OK: %d samples -> %s", audio.n_samples, outPath);
        }
    } else if (status != 0) {
        const char * err = qt_last_error ? qt_last_error() : "unknown";
        LOGE("qt_synthesize failed(%d): %s", status, err);
    }
    qt_audio_free(&audio);

    env->ReleaseStringUTFChars(jText, text);
    if (jInstruct) env->ReleaseStringUTFChars(jInstruct, instruct);
    if (jSpeaker)  env->ReleaseStringUTFChars(jSpeaker, speaker);
    if (jLang)     env->ReleaseStringUTFChars(jLang, lang);
    env->ReleaseStringUTFChars(jOutWav, outPath);
    return ret;
}

JNIEXPORT jboolean JNICALL
Java_com_tingben_app_engine_NativeEngine_ttsSetVoiceRef(
        JNIEnv * env, jobject, jlong handle, jfloatArray jPcm, jstring jRefText) {
    auto * q = (qt_context *)(intptr_t)handle;
    if (!q || !jPcm) return JNI_FALSE;
    const jsize n = env->GetArrayLength(jPcm);
    if (n <= 0) return JNI_FALSE;
    jfloat * arr = env->GetFloatArrayElements(jPcm, nullptr);
    if (!arr) return JNI_FALSE;
    std::vector<float> pcm((size_t)n);
    for (jsize i = 0; i < n; ++i) pcm[(size_t)i] = arr[i];
    env->ReleaseFloatArrayElements(jPcm, arr, JNI_ABORT);

    std::string txt;
    if (jRefText) {
        const char * s = env->GetStringUTFChars(jRefText, nullptr);
        if (s) { txt = s; env->ReleaseStringUTFChars(jRefText, s); }
    }
    const size_t nchars = txt.size();
    const bool hasPcm = !pcm.empty();
    bool cached = false;
    {
        std::lock_guard<std::mutex> lk(g_refMu);
        VoiceRefState & st = g_refs[q];
        releaseRefLocked(st);
        st.pcm = std::move(pcm);
        st.text = std::move(txt);
        auto fn = extractRefFn();
        if (fn && q && hasPcm &&
            fn(q, st.pcm.data(), (int)st.pcm.size(), &st.latent) == 0 &&
            st.latent.ref_spk_emb) {
            st.latentOk = true;
            cached = true;
        } else if (freeRefFn()) {
            freeRefFn()(&st.latent);
            st.latent = qt_voice_ref{};
        }
    }
    LOGI("ttsSetVoiceRef: %d samples, refText chars=%zu, latent=%s", (int)n, nchars,
         cached ? "cached" : "fallback-raw");
    return JNI_TRUE;
}

JNIEXPORT void JNICALL
Java_com_tingben_app_engine_NativeEngine_ttsClearVoiceRef(JNIEnv *, jobject, jlong handle) {
    auto * q = (qt_context *)(intptr_t)handle;
    if (!q) return;
    std::lock_guard<std::mutex> lk(g_refMu);
    auto it = g_refs.find(q);
    if (it != g_refs.end()) { releaseRefLocked(it->second); g_refs.erase(it); }
}

JNIEXPORT jstring JNICALL
Java_com_tingben_app_engine_NativeEngine_ttsSpeakers(
        JNIEnv * env, jobject, jlong handle) {
    auto * q = (qt_context *)(intptr_t)handle;
    if (!q || !qt_n_speakers) return env->NewStringUTF("");
    int n = qt_n_speakers(q);
    if (n <= 0) return env->NewStringUTF("");
    std::string joined;
    for (int i = 0; i < n; ++i) {
        const char * name = qt_speaker_name ? qt_speaker_name(q, i) : nullptr;
        if (!name || !name[0]) continue;
        if (!joined.empty()) joined += ",";
        joined += name;
    }
    return env->NewStringUTF(joined.c_str());
}

JNIEXPORT void JNICALL
Java_com_tingben_app_engine_NativeEngine_ttsFree(JNIEnv *, jobject, jlong handle) {
    auto * q = (qt_context *)(intptr_t)handle;
    if (!q) return;
    { std::lock_guard<std::mutex> lk(g_refMu);
      auto it = g_refs.find(q);
      if (it != g_refs.end()) { releaseRefLocked(it->second); g_refs.erase(it); } }
    qt_free(q);
    LOGI("ttsFree done");
}

}
