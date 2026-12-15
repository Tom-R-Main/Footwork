package org.footwork.Scratch;

import android.app.Activity;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.view.WindowInsets;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

public final class Board extends Activity {
    private final static int TEAL = 0xff095c59;
    private LinearLayout stack;
    private int changes;
    private int saves;

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private void add(View view, int height) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, height);
        params.bottomMargin = dp(16);
        stack.addView(view, params);
    }

    private TextView label(String value, int size) {
        TextView result = new TextView(this);
        result.setTextSize(size);
        result.setText(value);
        result.setTextColor(0xff1c2b36);
        add(result, -2);
        return result;
    }

    private void button(String title, int id, View.OnClickListener handler) {
        Button button = new Button(this);
        button.setId(id);
        button.setText(title);
        button.setTextColor(0xffffffff);
        button.setBackgroundColor(TEAL);
        button.setAllCaps(false);
        button.setOnClickListener(handler);
        add(button, dp(48));
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        ScrollView scroll = new ScrollView(this);
        scroll.setId(R.id.scroll_panel);
        scroll.setOnApplyWindowInsetsListener((view, windowInsets) -> {
            Insets bars = windowInsets.getInsets(WindowInsets.Type.systemBars()
                | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return windowInsets;
        });
        stack = new LinearLayout(this);
        stack.setOrientation(LinearLayout.VERTICAL);
        stack.setPadding(dp(24), dp(24), dp(24), dp(32));
        stack.setFocusableInTouchMode(true);
        scroll.addView(stack);
        label("FOOTWORK   /   SCRATCH", 13).setTextColor(TEAL);
        label("Orders", 32).setTypeface(Typeface.DEFAULT_BOLD);
        TextView orders = label("12 orders · All", 18);
        orders.setId(R.id.all_orders);
        button("Show open orders", R.id.apply_filter, view -> {
            orders.setId(R.id.filter_applied);
            orders.setText("4 open orders · Changes " + ++changes);
        });
        label("Project name", 18).setTypeface(Typeface.DEFAULT_BOLD);
        EditText name = new EditText(this);
        name.setId(R.id.project_name);
        name.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        name.setSingleLine(true);
        name.setText("Before");
        name.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        add(name, dp(48));
        TextView saved = new TextView(this);
        button("Save name", R.id.save_name, view -> {
            getSystemService(InputMethodManager.class).hideSoftInputFromWindow(name.getWindowToken(), 0);
            name.clearFocus();
            saved.setId(R.id.name_saved);
            saved.setText("Saved " + name.getText() + " · Saves " + ++saves);
        });
        add(saved, -2);
        label("Dispatch notes", 24).setTypeface(Typeface.DEFAULT_BOLD);
        for (int i = 1; i <= 16; ++i) {
            TextView parcel = label(String.format(java.util.Locale.ROOT,
                "Parcel %02d    ·    Ready to pack", i), 17);
            parcel.setTextColor(0xff546478);
            parcel.setMinimumHeight(dp(48));
        }
        label("End of dispatch notes", 18).setId(R.id.below_fold);
        setContentView(scroll);
    }
}
