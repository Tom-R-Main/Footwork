import UIKit

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    func application(
        _ application: UIApplication, configurationForConnecting session: UISceneSession,
        options: UIScene.ConnectionOptions
    ) -> UISceneConfiguration {
        let configuration = UISceneConfiguration(name: nil, sessionRole: session.role)
        configuration.delegateClass = SceneDelegate.self
        return configuration
    }
}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?

    func scene(
        _ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions
    ) {
        guard let scene = scene as? UIWindowScene else { return }
        let window = UIWindow(windowScene: scene)
        window.rootViewController = Board()
        window.makeKeyAndVisible()
        self.window = window
    }
}

final class Board: UIViewController {
    private let name = UITextField()
    private let stack = UIStackView()
    private var applications = 0
    private var saves = 0
    private let orders = UILabel()
    private let saved = UILabel()

    private func label(_ value: String, _ style: UIFont.TextStyle = .body) -> UILabel {
        let label = UILabel()
        label.text = value
        label.numberOfLines = 0
        label.font = .preferredFont(forTextStyle: style)
        label.adjustsFontForContentSizeCategory = true
        stack.addArrangedSubview(label)
        return label
    }

    private func button(_ title: String, _ id: String, _ action: Selector) {
        let button = UIButton(configuration: .filled())
        button.setTitle(title, for: .normal)
        button.accessibilityIdentifier = id
        button.addTarget(self, action: action, for: .touchUpInside)
        button.heightAnchor.constraint(greaterThanOrEqualToConstant: 48).isActive = true
        stack.addArrangedSubview(button)
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        view.tintColor = UIColor(red: 0.02, green: 0.36, blue: 0.35, alpha: 1)
        let scroll = UIScrollView()
        scroll.accessibilityIdentifier = "scroll_panel"
        scroll.keyboardDismissMode = .onDrag
        scroll.contentInsetAdjustmentBehavior = .never
        view.addSubview(scroll)
        scroll.translatesAutoresizingMaskIntoConstraints = false
        stack.translatesAutoresizingMaskIntoConstraints = false
        stack.axis = .vertical
        stack.spacing = 16
        scroll.addSubview(stack)
        let safe = view.safeAreaLayoutGuide
        let content = scroll.contentLayoutGuide
        NSLayoutConstraint.activate([
            scroll.leadingAnchor.constraint(equalTo: safe.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: safe.trailingAnchor),
            scroll.topAnchor.constraint(equalTo: safe.topAnchor),
            scroll.bottomAnchor.constraint(equalTo: view.keyboardLayoutGuide.topAnchor),
            stack.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 24),
            stack.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -24),
            stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 24),
            stack.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -32),
            stack.widthAnchor.constraint(equalTo: scroll.frameLayoutGuide.widthAnchor, constant: -48)
        ])
        label("FOOTWORK   /   SCRATCH", .caption1).textColor = view.tintColor
        _ = label("Orders", .largeTitle)
        orders.text = "12 orders · All"
        orders.accessibilityIdentifier = "all_orders"
        stack.addArrangedSubview(orders)
        button("Show open orders", "apply_filter", #selector(apply))
        _ = label("Project name", .headline)
        name.accessibilityLabel = "Project name"
        name.accessibilityIdentifier = "project_name"
        name.borderStyle = .roundedRect
        name.autocorrectionType = .no
        name.autocapitalizationType = .none
        name.text = "Before"
        name.heightAnchor.constraint(greaterThanOrEqualToConstant: 48).isActive = true
        stack.addArrangedSubview(name)
        button("Save name", "save_name", #selector(save))
        saved.numberOfLines = 0
        stack.addArrangedSubview(saved)
        _ = label("Dispatch notes", .title2)
        for i in 1...16 {
            let note = label(String(format: "Parcel %02d    ·    Ready to pack", i))
            note.textColor = .secondaryLabel
            note.heightAnchor.constraint(greaterThanOrEqualToConstant: 48).isActive = true
        }
        label("End of dispatch notes", .headline).accessibilityIdentifier = "below_fold"
    }

    @objc private func apply() {
        applications += 1
        orders.text = "4 open orders · Changes \(applications)"
        orders.accessibilityIdentifier = "filter_applied"
    }

    @objc private func save() {
        name.resignFirstResponder()
        saves += 1
        saved.text = "Saved \(name.text ?? "") · Saves \(saves)"
        saved.accessibilityIdentifier = "name_saved"
    }
}
