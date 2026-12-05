package com.biblioteca.reader

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/* 搜索下载器/换源页的"搜索栏"（3.9.14 从 ProbeScreen.kt 拆出）。
   拆的理由既是职责（站点 chips + 词条框 + 搜索按钮 是一块独立的输入区），
   也是预算：ProbeScreen.kt 加进"纯监控页"之后有效代码到了 511 行（上限 500，F005）。

   它只在**非监控模式**下渲染——从工具栏下载图标进来是看进度的，不是来搜索的。 */
@Composable
internal fun ProbeHead(s: ProbeState, running: Boolean, onSearch: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        probeSites().forEach { (k, label) ->
            val on = s.site == k
            Text(label, color = if (on) TXT else MUTED, fontSize = 12.sp, maxLines = 1,
                modifier = Modifier.clip(RoundedCornerShape(999.dp))
                    .background(if (on) ACCENT.copy(alpha = 0x33 / 255f) else CARD_BG2)
                    .border(1.dp, if (on) ACCENT else Color(0x24FFFFFF), RoundedCornerShape(999.dp))
                    .clickable {
                        if (s.site != k) {
                            s.site = k
                            s.works = null; s.sel = emptySet(); s.info = ""; s.err = ""
                            s.hasMore = false; s.nextStart = 2
                        }
                    }
                    .padding(horizontal = 10.dp, vertical = 6.dp))
        }
    }
    Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically) {
        OutlinedTextField(s.term, { s.term = it }, label = { Text(AppI18n.sf("在 %1 站内搜索", probeSiteLabel(s.site))) },
            singleLine = true, colors = appFieldColors(), modifier = Modifier.weight(1f))
        Spacer(Modifier.width(8.dp))
        Text(if (s.busy) AppI18n.s("搜索中…") else if (running) AppI18n.s("获取中…") else AppI18n.s("搜索"),
            color = if (running) MUTED else ACCENT, fontSize = 13.sp,
            modifier = Modifier.clip(RoundedCornerShape(999.dp))
                .background(ACCENT.copy(alpha = 0x22 / 255f)).border(1.dp, ACCENT, RoundedCornerShape(999.dp))
                .clickable(enabled = !s.busy && !running) { onSearch() }
                .padding(horizontal = 14.dp, vertical = 8.dp))
    }
    if (s.info.isNotEmpty()) {
        Text(s.info, color = MUTED, fontSize = 11.sp, modifier = Modifier.padding(12.dp, 0.dp, 12.dp, 6.dp))
    }
    if (s.err.isNotEmpty()) {
        Text(s.err, color = ERR, fontSize = 12.sp, modifier = Modifier.padding(horizontal = 12.dp))
    }
}
