package com.play2000m.markethub;

import android.Manifest;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.util.Log;
import androidx.activity.EdgeToEdge;
import com.getcapacitor.BridgeActivity;
import com.google.firebase.messaging.FirebaseMessaging;

public class MainActivity extends BridgeActivity {

    public static final String CHANNEL_ID = "market_updates";
    public static final String CHANNEL_NAME = "3분증시 업데이트 알림";
    public static final String TOPIC = "market_updates";
    private static final String TAG = "MarketPush";
    private static final int REQ_POST_NOTIFICATIONS = 1001;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        EdgeToEdge.enable(this);
        if (getBridge() != null && getBridge().getWebView() != null) {
            getBridge().getWebView().getSettings().setTextZoom(100);
        }
        createNotificationChannel();
        requestNotificationPermissionIfNeeded();
        subscribeMarketTopic();
    }

    private void createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            try {
                NotificationManager nm = getSystemService(NotificationManager.class);
                if (nm != null && nm.getNotificationChannel(CHANNEL_ID) == null) {
                    NotificationChannel ch = new NotificationChannel(
                            CHANNEL_ID, CHANNEL_NAME, NotificationManager.IMPORTANCE_DEFAULT);
                    ch.setDescription("미국증시·해외ETF·국내증시·경제지표 업데이트 알림");
                    nm.createNotificationChannel(ch);
                }
            } catch (Exception e) {
                Log.w(TAG, "알림 채널 생성 실패", e);
            }
        }
    }

    private void requestNotificationPermissionIfNeeded() {
        if (Build.VERSION.SDK_INT >= 33) {
            try {
                if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                    requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_POST_NOTIFICATIONS);
                }
            } catch (Exception e) {
                Log.w(TAG, "알림 권한 요청 실패", e);
            }
        }
    }

    private void subscribeMarketTopic() {
        try {
            FirebaseMessaging.getInstance().subscribeToTopic(TOPIC)
                    .addOnCompleteListener(task -> {
                        if (task.isSuccessful()) {
                            Log.i(TAG, "FCM topic 구독 완료: " + TOPIC);
                        } else {
                            Log.w(TAG, "FCM topic 구독 실패", task.getException());
                        }
                    });
        } catch (Exception e) {
            Log.w(TAG, "FCM topic 구독 오류", e);
        }
    }
}
