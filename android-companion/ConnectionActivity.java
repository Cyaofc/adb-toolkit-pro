package com.cyaofc.adbtoolkit.companion;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.os.Bundle;
import android.provider.Settings;
import android.view.Gravity;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

public final class ConnectionActivity extends Activity {
    private LinearLayout content;

    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(dp(24), dp(56), dp(24), dp(56));
        content.setBackgroundColor(0xff160d22);
        scroll.addView(content);
        setContentView(scroll);

        ImageView logo = new ImageView(this);
        logo.setImageResource(R.drawable.logo);
        logo.setContentDescription("ADB Toolkit PRO");
        logo.setScaleType(ImageView.ScaleType.FIT_CENTER);
        LinearLayout.LayoutParams imageSize = new LinearLayout.LayoutParams(dp(120), dp(96));
        imageSize.gravity = Gravity.CENTER_HORIZONTAL;
        content.addView(logo, imageSize);

        text("Conexión con ADB Toolkit PRO", 24);
        text("Conecta el teléfono y la computadora a la misma red Wi‑Fi.", 16);
        text("En Opciones de desarrollador, abre Depuración inalámbrica y elige Vincular dispositivo con código. En Windows, abre ADB por Wi‑Fi e introduce la dirección y el código que muestra Android.", 16);
        button("Abrir opciones de desarrollador", () -> {
            try {
                startActivity(new Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS));
            } catch (ActivityNotFoundException unavailable) {
                startActivity(new Intent(Settings.ACTION_SETTINGS));
            }
        });
        text("Para cortar la conexión, desactiva Depuración inalámbrica. Para quitar el acceso de esa computadora, elige el equipo vinculado en ese mismo menú y pulsa Olvidar.", 16);
        text("Si Opciones de desarrollador no aparece, abre Información del teléfono y toca siete veces Número de compilación.", 16);
    }

    private void text(String value, int size) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(0xfff2e7ff);
        view.setPadding(0, dp(12), 0, dp(10));
        content.addView(view);
    }

    private void button(String label, Runnable action) {
        Button button = new Button(this);
        button.setText(label);
        button.setOnClickListener(view -> action.run());
        content.addView(button);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
