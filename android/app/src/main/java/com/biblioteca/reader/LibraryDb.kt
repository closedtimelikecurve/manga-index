package com.biblioteca.reader

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONArray
import org.json.JSONObject

/**
 * 本地书架数据库（3.7.116「本地模式」地基）。
 *
 * 之前是 `meta/library.json`：整份读写 + 临时文件 rename，条目一多每次改一页进度都要
 * 全量序列化一遍，而且损坏只能靠按磁盘重建。现在换成 Android 原生 SQLite（零新增
 * Gradle 依赖，离线构建不受影响），一张 entries 表拆到字段级、一张 pending 表存待冲账
 * 进度，写入走事务。
 *
 * 数据迁移由 `LibraryStore.init` 负责：本库为空且旧 library.json 还在时，把旧 JSON
 * 全量导入后**改名留档**（不删除）。onUpgrade 一律只补表、绝不 DROP——书架是用户资产。
 */
internal class LibraryDb(ctx: Context) :
    SQLiteOpenHelper(ctx.applicationContext, DB_NAME, null, DB_VERSION) {

    companion object {
        private const val DB_NAME = "library.db"
        private const val DB_VERSION = 1
    }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE IF NOT EXISTS entries (" +
                "key TEXT PRIMARY KEY, grp TEXT NOT NULL, work TEXT NOT NULL, file TEXT NOT NULL, " +
                "size INTEGER NOT NULL, mtime INTEGER NOT NULL, pages INTEGER NOT NULL, " +
                "kinds TEXT NOT NULL, circle TEXT NOT NULL, personals TEXT NOT NULL, tags TEXT NOT NULL, " +
                "cover INTEGER NOT NULL, downloaded_at INTEGER NOT NULL, server_size INTEGER NOT NULL, " +
                "server_mtime REAL NOT NULL, stale INTEGER NOT NULL, last_page INTEGER NOT NULL, " +
                "finished INTEGER NOT NULL, last_read_at INTEGER NOT NULL)")
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_entries_work ON entries(work)")
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_entries_grp ON entries(grp)")
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_entries_circle ON entries(circle)")
        db.execSQL("CREATE TABLE IF NOT EXISTS pending (" +
                "key TEXT PRIMARY KEY, page INTEGER NOT NULL, finished INTEGER, at INTEGER NOT NULL)")
    }

    /** 只补表：所有 DDL 都是 IF NOT EXISTS，升版不会动已有行。 */
    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        onCreate(db)
    }

    fun loadAll(): Pair<List<LibraryStore.Entry>, List<LibraryStore.PendingReading>> {
        val es = mutableListOf<LibraryStore.Entry>()
        readableDatabase.query("entries", null, null, null, null, null, null).use { c ->
            while (c.moveToNext()) es.add(entryFromCursor(c))
        }
        val ps = mutableListOf<LibraryStore.PendingReading>()
        readableDatabase.query("pending", null, null, null, null, null, null).use { c ->
            val k = c.getColumnIndexOrThrow("key")
            val pg = c.getColumnIndexOrThrow("page")
            val fin = c.getColumnIndexOrThrow("finished")
            val at = c.getColumnIndexOrThrow("at")
            while (c.moveToNext()) {
                ps.add(LibraryStore.PendingReading(c.getString(k), c.getInt(pg),
                    if (c.isNull(fin)) null else c.getInt(fin) == 1, c.getLong(at)))
            }
        }
        return es to ps
    }

    /** 整表替换放在一个事务里：中途失败回滚，不会留下半张书架。 */
    fun replaceAll(entries: Collection<LibraryStore.Entry>,
                   pending: Collection<LibraryStore.PendingReading>) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            db.delete("entries", null, null)
            db.delete("pending", null, null)
            for (e in entries) db.insertWithOnConflict(
                "entries", null, entryValues(e), SQLiteDatabase.CONFLICT_REPLACE)
            for (p in pending) db.insertWithOnConflict(
                "pending", null, pendingValues(p), SQLiteDatabase.CONFLICT_REPLACE)
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    private fun entryValues(e: LibraryStore.Entry): ContentValues = ContentValues().apply {
        put("key", e.key); put("grp", e.group); put("work", e.work); put("file", e.file)
        put("size", e.size); put("mtime", e.mtime); put("pages", e.pages)
        put("kinds", JSONArray(e.kinds).toString())
        put("circle", e.circle)
        put("personals", JSONArray(e.personals).toString())
        put("tags", tagsToJson(e.tags))
        put("cover", if (e.cover) 1 else 0)
        put("downloaded_at", e.downloadedAt); put("server_size", e.serverSize)
        put("server_mtime", e.serverMtime)
        put("stale", if (e.stale) 1 else 0); put("last_page", e.lastPage)
        put("finished", if (e.finished) 1 else 0); put("last_read_at", e.lastReadAt)
    }

    private fun pendingValues(p: LibraryStore.PendingReading): ContentValues = ContentValues().apply {
        put("key", p.key); put("page", p.page)
        if (p.finished == null) putNull("finished") else put("finished", if (p.finished) 1 else 0)
        put("at", p.at)
    }

    private fun entryFromCursor(c: android.database.Cursor): LibraryStore.Entry {
        fun str(n: String) = c.getString(c.getColumnIndexOrThrow(n))
        fun long(n: String) = c.getLong(c.getColumnIndexOrThrow(n))
        fun int(n: String) = c.getInt(c.getColumnIndexOrThrow(n))
        return LibraryStore.Entry(
            key = str("key"), group = str("grp"), work = str("work"), file = str("file"),
            size = long("size"), mtime = long("mtime"), pages = int("pages"),
            kinds = strArrayFromJson(str("kinds")), circle = str("circle"),
            personals = strArrayFromJson(str("personals")), tags = tagsFromJson(str("tags")),
            cover = int("cover") == 1, downloadedAt = long("downloaded_at"),
            serverSize = long("server_size"),
            serverMtime = c.getDouble(c.getColumnIndexOrThrow("server_mtime")),
            stale = int("stale") == 1, lastPage = int("last_page"),
            finished = int("finished") == 1, lastReadAt = long("last_read_at"))
    }

    private fun tagsToJson(tags: List<Pair<String, String>>): String = JSONArray().apply {
        for ((t, n) in tags) put(JSONObject().put("type", t).put("name", n))
    }.toString()

    private fun tagsFromJson(s: String): List<Pair<String, String>> {
        val out = mutableListOf<Pair<String, String>>()
        try {
            val a = JSONArray(s)
            for (i in 0 until a.length()) {
                val o = a.getJSONObject(i)
                out.add(o.optString("type") to o.optString("name"))
            }
        } catch (_: Exception) { }
        return out
    }

    private fun strArrayFromJson(s: String): List<String> {
        val out = mutableListOf<String>()
        try {
            val a = JSONArray(s)
            for (i in 0 until a.length()) {
                val v = a.optString(i)
                if (v.isNotEmpty()) out.add(v)
            }
        } catch (_: Exception) { }
        return out
    }
}
