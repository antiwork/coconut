import CryptoKit
import Foundation
import Security
import UserNotifications

// The notification service of the Exact app, in place of ios/CoconutNotificationService (which goes when the Swift app
// stops shipping). The relay sends a fixed text with the payload that the Mac sealed for this iPhone
// (backend/coconut/push.py, relay/src/apns.js). This opens the payload and shows its title and text; the payload's
// `navigate` is what Exact opens on a tap. The key is the item that the app keeps as `coconut-push` (exact/push.ts).
// Without the item, or when a check fails, the notification keeps the relay's text. It runs no Contract or TypeScript.
final class NotificationService: UNNotificationServiceExtension {
    override func didReceive(_ request: UNNotificationRequest,
                             withContentHandler contentHandler: @escaping (UNNotificationContent) -> Void) {
        guard let content = request.content.mutableCopy() as? UNMutableNotificationContent else {
            contentHandler(request.content); return
        }
        if let payload = opened(request.content.userInfo) { NotificationContent.apply(payload, to: content) }
        contentHandler(content)
    }

    /// What push.ts keeps: the phone's X25519 key, the Mac's sender key and the device ID, the keys in standard base64.
    private struct Kept: Decodable {
        let privateKey: Data
        let sender: Data
        let deviceId: String
    }

    /// The pairing of app.ts (`coconut-pairing`), which the app forgets when the pairing ends.
    private struct Pairing: Decodable {
        let deviceId: String
    }

    private func opened(_ info: [AnyHashable: Any]) -> [String: Any]? {
        // JSONSerialization raises an exception, not an error, for a value that is not JSON. That stops the extension.
        guard let value = info["coconut_encrypted"], JSONSerialization.isValidJSONObject(value),
              let json = try? JSONSerialization.data(withJSONObject: value),
              let envelope = try? JSONDecoder().decode(PushEnvelope.self, from: json),
              let kept = item(Kept.self, "coconut-push"),
              item(Pairing.self, "coconut-pairing")?.deviceId == kept.deviceId,
              let key = try? Curve25519.KeyAgreement.PrivateKey(rawRepresentation: kept.privateKey),
              let sender = try? Curve25519.KeyAgreement.PublicKey(rawRepresentation: kept.sender),
              let data = try? envelope.open(recipient: key, sender: sender),
              let payload = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              (payload["coconut"] as? [String: Any])?["device_id"] as? String == kept.deviceId else { return nil }
        return payload
    }

    /// Exact's Keychain store keeps a secret as a generic password: the service is the app's bundle ID, the account the
    /// secret's name. This extension's bundle ID is the app's with `.notifications` after it.
    private func item<T: Decodable>(_ type: T.Type, _ account: String) -> T? {
        let suffix = ".notifications"
        guard let id = Bundle.main.bundleIdentifier, id.hasSuffix(suffix) else { return nil }
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: String(id.dropLast(suffix.count)), kSecAttrAccount as String: account,
            kSecReturnData as String: true, kSecMatchLimit as String: kSecMatchLimitOne]
        var result: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess, let data = result as? Data else { return nil }
        return try? JSONDecoder().decode(type, from: data)
    }
}
