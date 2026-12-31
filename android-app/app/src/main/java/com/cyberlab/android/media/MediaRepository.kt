package com.cyberlab.android.media

import android.content.Context
import android.content.Intent
import android.graphics.BitmapFactory
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.provider.OpenableColumns
import android.util.Log
import androidx.documentfile.provider.DocumentFile
import com.cyberlab.android.Lab
import com.cyberlab.android.core.FileEntryDto
import com.cyberlab.android.core.FileListingRequest
import com.cyberlab.android.core.MediaItem
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.Instant

enum class UploadState { SELECTED, UPLOADING, UPLOADED, FAILED }

data class PickedItem(
    val uri: Uri,
    val name: String,
    val sizeBytes: Long,
    val mimeType: String,
    val width: Int? = null,
    val height: Int? = null,
    val durationMs: Long? = null,
    val source: String,
    val state: UploadState = UploadState.SELECTED,
    val error: String? = null,
)

data class DirEntry(val uri: Uri, val name: String, val sizeBytes: Long, val mimeType: String, val lastModified: Long, val isDirectory: Boolean)

/**
 * User-selected media (Android Photo Picker) and user-selected folders (Storage Access
 * Framework). The app never enumerates shared storage on its own: it can only see items
 * the user explicitly picked, and uploads only what the user taps.
 */
class MediaRepository(private val context: Context, private val lab: Lab) {
    private val prefs = context.getSharedPreferences("lab_files", Context.MODE_PRIVATE)

    private val _picked = MutableStateFlow<List<PickedItem>>(emptyList())
    val picked: StateFlow<List<PickedItem>> = _picked
    private val _dir = MutableStateFlow<Uri?>(prefs.getString("tree", null)?.let(Uri::parse))
    val directory: StateFlow<Uri?> = _dir
    private val _entries = MutableStateFlow<List<DirEntry>>(emptyList())
    val entries: StateFlow<List<DirEntry>> = _entries
    private val _fileStates = MutableStateFlow<Map<Uri, UploadState>>(emptyMap())
    val fileStates: StateFlow<Map<Uri, UploadState>> = _fileStates
    private val _offers = MutableStateFlow<List<MediaItem>>(emptyList())
    val offers: StateFlow<List<MediaItem>> = _offers

    // ------------------------------------------------------------------ Photo Picker
    fun onPicked(uris: List<Uri>) {
        if (uris.isEmpty()) return
        lab.scope.launch(Dispatchers.IO) {
            val items = uris.mapNotNull { describe(it, "photo_picker") }
            _picked.update { old -> (items + old).distinctBy { it.uri } }
            lab.report("media.selected", "User picked ${items.size} item(s) with the Android Photo Picker",
                data = mapOf("count" to items.size.toString()))
            lab.log("Picked ${items.size} item(s) - nothing is uploaded until you tap Upload")
        }
    }

    private fun describe(uri: Uri, source: String): PickedItem? = try {
        var name = "item"
        var size = -1L
        context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { c ->
            if (c.moveToFirst()) {
                name = c.getString(0) ?: name
                if (!c.isNull(1)) size = c.getLong(1)
            }
        }
        val mime = context.contentResolver.getType(uri) ?: "application/octet-stream"
        var w: Int? = null
        var h: Int? = null
        var dur: Long? = null
        if (mime.startsWith("image/")) {
            val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            context.contentResolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, o) }
            if (o.outWidth > 0) { w = o.outWidth; h = o.outHeight }
        } else if (mime.startsWith("video/")) {
            MediaMetadataRetriever().apply {
                setDataSource(context, uri)
                w = extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH)?.toIntOrNull()
                h = extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT)?.toIntOrNull()
                dur = extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull()
                release()
            }
        }
        PickedItem(uri, name, size, mime, w, h, dur, source)
    } catch (e: Exception) {
        Log.w(TAG, "describe failed: ${e.message}")
        null
    }

    fun upload(item: PickedItem) {
        setPicked(item.uri) { it.copy(state = UploadState.UPLOADING, error = null) }
        lab.scope.launch {
            try {
                lab.api.upload(item.name, item.mimeType, item.sizeBytes, item.source,
                    { context.contentResolver.openInputStream(item.uri) ?: error("cannot open") }, item.width, item.height, item.durationMs)
                setPicked(item.uri) { it.copy(state = UploadState.UPLOADED) }
                lab.log("Uploaded ${item.name}")
            } catch (e: Exception) {
                setPicked(item.uri) { it.copy(state = UploadState.FAILED, error = e.message) }
                lab.log("Upload of ${item.name} failed: ${e.message}")
            }
        }
    }

    fun removePicked(item: PickedItem) = _picked.update { l -> l.filterNot { it.uri == item.uri } }

    private fun setPicked(uri: Uri, f: (PickedItem) -> PickedItem) = _picked.update { l -> l.map { if (it.uri == uri) f(it) else it } }

    // ------------------------------------------------------------------ Storage Access Framework
    fun onDirectoryPicked(uri: Uri?) {
        if (uri == null) return
        try {
            context.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        } catch (e: SecurityException) {
            Log.w(TAG, "persist permission: ${e.message}")
        }
        prefs.edit().putString("tree", uri.toString()).apply()
        _dir.value = uri
        lab.report("file.directory_selected", "User granted access to one folder via the Storage Access Framework")
        lab.log("Folder access granted by you: ${DocumentFile.fromTreeUri(context, uri)?.name}")
        refreshDirectory()
    }

    fun forgetDirectory() {
        _dir.value?.let {
            try {
                context.contentResolver.releasePersistableUriPermission(it, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
            } catch (e: Exception) {
            }
        }
        prefs.edit().remove("tree").apply()
        _dir.value = null
        _entries.value = emptyList()
        lab.log("Folder access released")
    }

    fun directoryName(): String = _dir.value?.let { DocumentFile.fromTreeUri(context, it)?.name } ?: "—"

    fun refreshDirectory() {
        val tree = _dir.value ?: return
        lab.scope.launch(Dispatchers.IO) {
            val root = DocumentFile.fromTreeUri(context, tree)
            _entries.value = root?.listFiles()?.take(500)?.map {
                DirEntry(it.uri, it.name ?: "?", it.length(), it.type ?: if (it.isDirectory) "inode/directory" else "application/octet-stream",
                    it.lastModified(), it.isDirectory)
            }?.sortedWith(compareBy({ !it.isDirectory }, { it.name.lowercase() })) ?: emptyList()
        }
    }

    fun shareListing() {
        lab.scope.launch {
            try {
                lab.api.shareListing(FileListingRequest(directoryName(), _entries.value.map {
                    FileEntryDto(it.name.take(255), it.sizeBytes, it.mimeType.take(100),
                        if (it.lastModified > 0) Instant.ofEpochMilli(it.lastModified).toString() else null, it.isDirectory)
                }))
                lab.log("Shared the listing of '${directoryName()}' (${_entries.value.size} entries)")
                lab.toast("Listing shared with the lab")
            } catch (e: Exception) {
                lab.toast("Share failed: ${e.message}")
            }
        }
    }

    fun uploadEntry(entry: DirEntry) {
        _fileStates.update { it + (entry.uri to UploadState.UPLOADING) }
        lab.scope.launch {
            try {
                lab.api.upload(entry.name, entry.mimeType, entry.sizeBytes, "saf",
                    { context.contentResolver.openInputStream(entry.uri) ?: error("cannot open") })
                _fileStates.update { it + (entry.uri to UploadState.UPLOADED) }
                lab.log("Uploaded ${entry.name} from the selected folder")
            } catch (e: Exception) {
                _fileStates.update { it + (entry.uri to UploadState.FAILED) }
                lab.toast("Upload failed: ${e.message}")
            }
        }
    }

    // ------------------------------------------------------------------ offers from the dashboard
    fun refreshOffers() {
        lab.scope.launch {
            try {
                _offers.value = lab.api.offers()
            } catch (e: Exception) {
                Log.w(TAG, "offers: ${e.message}")
            }
        }
    }

    /** Saves an offered file into the folder the user selected (user taps Save). */
    fun saveOffer(item: MediaItem) {
        val tree = _dir.value
        if (tree == null) {
            lab.toast("Choose a folder first (Files → Choose folder)")
            return
        }
        lab.scope.launch {
            try {
                withContext(Dispatchers.IO) {
                    val dir = DocumentFile.fromTreeUri(context, tree) ?: error("folder unavailable")
                    val target = dir.createFile(item.mimeType, item.originalName) ?: error("cannot create file")
                    lab.api.downloadOffer(item.id) { input ->
                        context.contentResolver.openOutputStream(target.uri)?.use { out -> input.copyTo(out) } ?: error("cannot write")
                    }
                }
                lab.report("file.saved", "User saved offered file '${item.originalName}' into their chosen folder")
                lab.log("Saved ${item.originalName} to ${directoryName()}")
                refreshOffers()
                refreshDirectory()
            } catch (e: Exception) {
                lab.toast("Save failed: ${e.message}")
            }
        }
    }

    companion object {
        private const val TAG = "MediaRepository"
    }
}
