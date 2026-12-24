package com.play2000m.markethub;

import android.Manifest;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.util.Log;
import androidx.core.app.NotificationCompat;
import androidx.core.content.ContextCompat;
import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;

/**
 * FCM 푸시 수신 → market_updates 채널 알림 표시.
 * notification 메시지와 data 메시지 모두 처리하며, 알림 권한이 없으면 예외 없이 조용히 넘어간다.
 */
public class MarketMessagingService extends FirebaseMessagingService {

    private static final String TAG = "MarketPush";
    private static final String CHANNEL_ID = "market_updates";
    private static final String CHANNEL_NAME = "3분증시 업데이트 알림";

    @Override
    public void onMessageReceived(RemoteMessage message) {
        try {
            String title = null;
            String body = null;
            if (message.getNotification() != null) {
                title = message.getNotification().getTitle();
                body = message.getNotification().getBody();
            }
            if (message.getData() != null) {
                if (title == null || title.isEmpty()) title = message.getData().get("title");
                if (body == null || body.isEmpty()) body = message.getData().get("body");
            }
            if (title == null || title.isEmpty()) title = "3분증시";
            if (body == null) body = "";
            showNotification(title, body);
        } catch (Exception e) {
            Log.w(TAG, "onMessageReceived 처리 오류", e);
        }
    }

    private void showNotification(String title, String body) {
        if (Build.VERSION.SDK_INT >= 33
                && ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            Log.i(TAG, "알림 권한 없음 — 알림 표시 생략");
            return;
        }
        try {
            ensureChannel();

            Intent intent = new Intent(this, MainActivity.class);
            intent.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            int flags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
            PendingIntent pi = PendingIntent.getActivity(this, 0, intent, flags);

            NotificationCompat.Builder builder = new NotificationCompat.Builder(this, CHANNEL_ID)
                    .setSmallIcon(R.drawable.ic_stat_market)
                    .setContentTitle(title)
                    .setContentText(body)
                    .setStyle(new NotificationCompat.BigTextStyle().bigText(body))
                    .setAutoCancel(true)
                    .setPriority(NotificationCompat.PRIORITY_DEFAULT)
                    .setContentIntent(pi);

            NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
            if (nm == null) return;
            int id = (int) (System.currentTimeMillis() & 0x7fffffff);
            nm.notify(id, builder.build());
        } catch (Exception e) {
            Log.w(TAG, "알림 표시 오류", e);
        }
    }

    private void ensureChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
            if (nm != null && nm.getNotificationChannel(CHANNEL_ID) == null) {
                NotificationChannel ch = new NotificationChannel(
                        CHANNEL_ID, CHANNEL_NAME, NotificationManager.IMPORTANCE_DEFAULT);
                ch.setDescription("미국증시·해외ETF·국내증시·경제지표 업데이트 알림");
                nm.createNotificationChannel(ch);
            }
        }
    }

    @Override
    public void onNewToken(String token) {
        super.onNewToken(token);
        Log.i(TAG, "FCM 토큰 갱신됨");
    }
}
