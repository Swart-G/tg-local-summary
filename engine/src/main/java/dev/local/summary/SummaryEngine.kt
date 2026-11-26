package dev.local.summary

import android.content.Context
import android.os.*
import com.google.mlkit.common.internal.CommonComponentRegistrar
import com.google.mlkit.common.sdkinternal.MlKitContext
import com.google.mlkit.genai.common.FeatureStatus
import com.google.mlkit.genai.common.GenAiException
import com.google.mlkit.genai.prompt.*
import java.io.File
import kotlinx.coroutines.*
import org.json.JSONArray

/** Only framework classes cross the plugin/DexClassLoader boundary. */
class SummaryEngine(private val context: Context) {
    companion object {
        @JvmStatic fun connect(context: Context): Messenger {
            check(Looper.myLooper() == Looper.getMainLooper())
            val engine = SummaryEngine(context.applicationContext)
            return Messenger(Handler(Looper.getMainLooper()) { message ->
                val id = message.data.getString("request_id") ?: ""
                when (message.what) {
                    1, 4 -> message.replyTo?.let {
                        engine.start(id, message.data.getString("path") ?: "", it,
                            message.what == 4, message.data.getBoolean("detailed"))
                    }
                    2 -> if (engine.token == id) engine.job?.cancel()
                    3 -> engine.close()
                }
                true
            })
        }
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var job: Job? = null
    private var token: String? = null
    private var closed = false
    private var model: GenerativeModel? = null

    init { MlKitContext.initializeIfNeeded(context, listOf(CommonComponentRegistrar())) }

    private fun start(id: String, path: String, reply: Messenger, probe: Boolean, detailed: Boolean) {
        var sequence = 0
        fun emit(kind: Int, text: String = "", code: String = "") {
            reply.send(Message.obtain().apply {
                what = kind
                data = Bundle().apply {
                    putString("request_id", id)
                    putInt("sequence", ++sequence)
                    putString("text", text)
                    putString("error", code)
                }
            })
        }
        if (closed || job?.isCompleted == false) { emit(104, code = "BUSY"); return }
        token = id
        job = scope.launch(start = CoroutineStart.LAZY) {
            var inputFile: File? = null
            try {
                emit(101, "Проверяю локальную модель…")
                val client = model ?: Generation.getClient().also { model = it }
                val status = withTimeout(60_000) { client.checkStatus() }
                if (probe) {
                    val text = when (status) {
                        FeatureStatus.AVAILABLE -> "Gemini Nano доступна на устройстве."
                        FeatureStatus.DOWNLOADABLE -> "Модель доступна для загрузки. При первом запуске AICore загрузит её; текст переписки обрабатывается на телефоне."
                        FeatureStatus.DOWNLOADING -> "AICore уже загружает модель. Повторите проверку после загрузки."
                        else -> "Прямой доступ к Gemini Nano недоступен в текущей конфигурации AICore."
                    }
                    emit(103, text)
                    return@launch
                }
                when (status) {
                    FeatureStatus.AVAILABLE -> Unit
                    FeatureStatus.DOWNLOADABLE -> {
                        emit(101, "AICore загружает модель для работы на телефоне…")
                        withTimeout(900_000) { client.download().collect { } }
                        check(client.checkStatus() == FeatureStatus.AVAILABLE) { "MODEL_DOWNLOAD_FAILED" }
                    }
                    FeatureStatus.DOWNLOADING -> error("MODEL_DOWNLOADING")
                    else -> error("MODEL_UNAVAILABLE")
                }
                val blocks = withContext(Dispatchers.IO) {
                    val root = File(context.cacheDir, "local_summary").canonicalFile
                    val file = File(path).canonicalFile
                    check(file.parentFile == root && file.name == "$id.json") { "INVALID_INPUT_FILE" }
                    inputFile = file
                    check(file.isFile && file.length() in 1..32_000_000) { "INVALID_INPUT_FILE" }
                    val array = JSONArray(file.readText(Charsets.UTF_8))
                    List(array.length()) { index ->
                        val item = array.getJSONObject(index)
                        Block(item.getString("label"), item.getString("text"))
                    }.also { check(it.isNotEmpty()) { "EMPTY_INPUT" } }
                }
                // Data is only needed in memory from here on, including during model inference.
                inputFile?.delete()
                val adapter = object : SummaryModel {
                    override suspend fun count(prompt: String): Int = withTimeout(60_000) {
                        client.countTokens(request(prompt)).totalTokens
                    }
                    override suspend fun generate(prompt: String): String {
                        var retries = 0
                        while (true) {
                            try {
                                val result = withTimeout(180_000) { client.generateContent(request(prompt)) }
                                val candidate = result.candidates.firstOrNull() ?: error("EMPTY_RESPONSE")
                                check(candidate.finishReason != Candidate.FinishReason.MAX_TOKENS) { "OUTPUT_TRUNCATED" }
                                check(candidate.finishReason == Candidate.FinishReason.STOP) { "MODEL_STOPPED" }
                                return candidate.text
                            } catch (e: GenAiException) {
                                // Respect only explicit SDK backoff, or brief engine contention.
                                val wait = e.retryDelay.toMillis().takeIf { it > 0 }
                                    ?: if (e.errorCode == GenAiException.ErrorCode.BUSY) 5_000L else throw e
                                if (retries++ >= 3 || wait !in 1..120_000) throw e
                                emit(101, "Модель просит подождать: ${(wait + 999) / 1000} с. Затем продолжу…")
                                delay(wait)
                            }
                        }
                    }
                }
                val limit = withTimeout(60_000) { client.getTokenLimit() }
                val result = SummaryPipeline(adapter, limit, detailed) { emit(101, it) }.summarize(blocks)
                emit(103, result)
            } catch (e: TimeoutCancellationException) {
                runCatching { emit(104, code = "MODEL_TIMEOUT") }
            } catch (e: CancellationException) {
                runCatching { emit(105, code = "CANCELLED") }
            } catch (e: Exception) {
                val code = when (e) {
                    is GenAiException -> "GENAI_${e.errorCode}_${e.aiCoreErrorType}_${e.aiCoreErrorCode}"
                    is IllegalStateException -> e.message?.takeIf { it.matches(Regex("[A-Z_]+")) } ?: "ENGINE_ERROR"
                    else -> "ENGINE_${e.javaClass.simpleName}"
                }
                // Never log chat text, model responses, names, or exception messages.
                runCatching { emit(104, code = code) }
            } finally {
                inputFile?.delete()
                if (token == id) token = null
            }
        }
        job!!.start()
    }

    private fun request(prompt: String) = generateContentRequest(TextPart(prompt)) {
        temperature = 0.2f
        candidateCount = 1
        enableThinking = false
    }

    private fun close() {
        closed = true
        val previous = job
        previous?.cancel()
        scope.launch {
            previous?.join()
            model?.close()
            model = null
            scope.cancel()
        }
    }
}
